"""Server-computed business data tools for the agentic voice assistant (D42).

The model reasons and writes the reply; these functions only guarantee the numbers. Every amount comes from
the same domain functions the reports and the settlement preview use, and nothing is posted. Each tool
returns:
  data    - structured numbers (paise strings, exact quantities); data["amounts"] lists every amount with a
            stable key, label, unsigned paise, display string and direction ("to_pay" = business pays the
            party, "to_receive" = party pays the business, "in"/"out" = money movement, null = plain figure),
            so a grounding check can match each amount in the reply;
  facts   - short English factual lines with every amount explicit and labelled;
  text_hi / text_en - optional ready-made fallback replies (no minus signs, at most 3 lines).
snapshot() builds the compact per-turn business context.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.context import WorkspaceContext, resolve_membership, workspace_transaction
from app.db import fetch_all, fetch_one
from app.documents import reports
from app.documents.money import format_qty, indian_group
from app.domain.accounting import live, outstanding_advances, plan_recovery, recovery_cap
from app.domain.lots import load_lots
from app.domain.parties import load_party, party_balances
from app.domain.payments import Settlement
from app.domain.values import UNITS, today_kolkata
from app.identity import Actor

PERIODS = ("today", "week", "month")
_PARTY_ACCOUNTS = ("buyer_receivable", "fee_receivable", "farmer_advance_receivable", "farmer_payable", "party_credit")
_UNIT_HI = {"crate": "crate", "peti": "peti", "bag": "bori", "kg": "kilo", "quintal": "quintal"}
_MODE_HI = {"cash": "nakad", "upi": "UPI", "bank": "bank"}
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


# ---------------------------------------------------------------- formatting


def inr(paise: int | str) -> str:
    """Absolute amount, Indian grouping, paise only when non-zero: ₹1,25,000 / ₹14,840.50. Never signed."""
    rupees, rem = divmod(abs(int(paise)), 100)
    return f"₹{indian_group(rupees)}" + (f".{rem:02d}" if rem else "")


def _d(day: date) -> str:
    return f"{day.day} {_MONTHS[day.month - 1]}"


def _qty(q: Any, unit: str, hi: bool) -> str:
    return f"{format_qty(str(q))} {_UNIT_HI.get(unit, unit) if hi else unit}"


def _rate(rate: Any) -> str:
    r = Decimal(str(rate))
    return inr(int(r * 100)) if r == r.quantize(Decimal("0.01")) else f"₹{format_qty(str(r))}"


def _owe(name: str, paise: int, hi: bool) -> str:
    """Direction words for a party position: positive = the business pays the party."""
    if paise > 0:
        return f"{name} ko dena hai {inr(paise)}" if hi else f"to pay {name} {inr(paise)}"
    if paise < 0:
        return f"{name} se lena hai {inr(paise)}" if hi else f"to receive from {name} {inr(paise)}"
    return f"{name} ka hisaab barabar" if hi else f"{name} is settled up (nothing due)"


def amount(
    key: str, label: str, paise: int | str, direction: str | None = None, party: str | None = None
) -> dict[str, Any]:
    """A labelled amount. direction="party" derives to_pay/to_receive/nil from the sign (positive = the business
    pays the party); "flow" derives in/out. paise is always unsigned; the sign lives in direction."""
    v = int(paise)
    if direction == "party":
        direction = "to_pay" if v > 0 else "to_receive" if v < 0 else "nil"
    elif direction == "flow":
        direction = "in" if v >= 0 else "out"
    out: dict[str, Any] = {"key": key, "label": label, "paise": str(abs(v)), "display": inr(v), "direction": direction}
    if party:
        out["party"] = party
    return out


def fact(a: dict[str, Any]) -> str:
    """Grounding-friendly line: "<label> <₹amount> [<direction> [<party>]]", e.g. "Lot L-0001 net ₹14,840 to_pay
    Ramesh (F-101)"."""
    tail = f" {a['direction']}" if a["direction"] else ""
    if a["direction"] in ("to_pay", "to_receive", "nil") and a.get("party"):
        tail += f" {a['party']}"
    return f"{a['label']} {a['display']}{tail}"


def _out(
    text_hi: list[str],
    text_en: list[str],
    data: dict[str, Any],
    amounts: list[dict[str, Any]] | None = None,
    facts: list[str] | None = None,
) -> dict[str, Any]:
    amounts = amounts or []
    data = {**data, "amounts": amounts}
    lines = list(facts or []) + [fact(a) for a in amounts]
    return {"data": data, "facts": lines, "text_hi": "\n".join(text_hi[:3]), "text_en": "\n".join(text_en[:3])}


def _refusal(capability: str) -> dict[str, Any]:
    return _out(
        ["Maaf kijiye, yeh poore karobar ka hisaab sirf report dekhne wale dekh sakte hain."],
        ["Sorry, business-wide totals need the 'view reports' permission."],
        {"refused": capability},
        facts=["Refused: this user lacks the view_reports permission for business-wide totals."],
    )


def _missing(hi: str, en: str) -> dict[str, Any]:
    return _out([hi], [en], {"found": False}, facts=[f"Not found: {en}"])


def _uuid(v: UUID | str) -> UUID | None:
    try:
        return v if isinstance(v, UUID) else UUID(str(v))
    except ValueError:
        return None


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _sales_expr(sales: list[dict[str, Any]], hi: bool) -> str:
    if len(sales) > 3:
        return f"{len(sales)} {'bikri' if hi else 'sales'}"
    return " + ".join(f"{format_qty(str(s['quantity']))}×{_rate(s['rate_rupees'])}" for s in sales)


# ---------------------------------------------------------------- shared reads


async def _stock(conn: AsyncConnection, lot_ids: list[UUID]) -> list[dict[str, Any]]:
    if not lot_ids:
        return []
    want = {str(i) for i in lot_ids}
    return [r for r in await reports.lot_stock_rows(conn) if r["lot_id"] in want]


async def _unsettled_lots(conn: AsyncConnection, farmer_id: UUID, lot_id: UUID | None) -> list[UUID]:
    rows = await fetch_all(
        conn,
        f"""
        SELECT s.lot_id, min(s.created_at) AS first FROM sale s
        WHERE s.farmer_id = :f AND s.deal_mode = 'full_settlement' AND {live("s")}
          {"AND s.lot_id = :lot" if lot_id else ""}
          AND NOT EXISTS (SELECT 1 FROM settlement_item i JOIN settlement st ON st.id = i.settlement_id
                          WHERE i.sale_id = s.id AND {live("st")})
        GROUP BY s.lot_id ORDER BY first, s.lot_id
        """,
        {"f": farmer_id, "lot": lot_id},
    )
    return [r["lot_id"] for r in rows]


async def provisional_settlement(
    conn: AsyncConnection, ctx: WorkspaceContext, farmer_id: UUID, lot_id: UUID | None = None
) -> dict[str, Any] | None:
    """Settlement preview for every unsettled sold lot of the farmer, as consecutive lot settlements would post
    it: the Settlement kind's own evaluation per lot, then outstanding advances recovered oldest first under the
    same cap (positive proceeds still payable). No draft, no posting."""
    lot_ids = await _unsettled_lots(conn, farmer_id, lot_id)
    if not lot_ids:
        return None
    kind = Settlement()
    bal = (await party_balances(conn, farmer_id))["balances"]
    payable = int(bal["farmer_payable_paise"])
    remaining = [(a["advance_id"], int(a["outstanding_paise"])) for a in await outstanding_advances(conn, farmer_id)]
    lots: list[dict[str, Any]] = []
    for lid in lot_ids:
        p = await kind.evaluate(conn, ctx, kind.normalize({"subject": "lot", "lot_id": str(lid), "advance_ids": []}))
        p = p.preview
        proceeds = int(p["proceeds_before_recovery_paise"])
        recs = plan_recovery([r for r in remaining if r[1] > 0], recovery_cap(proceeds, payable))
        taken = dict(recs)
        remaining = [(aid, amt - taken.get(aid, 0)) for aid, amt in remaining]
        recovery = sum(taken.values())
        payable -= recovery
        lots.append(
            {
                "lot_id": str(lid),
                "lot_ref": p["lots"][0],
                "sales": p["sales"],
                "gross_paise": p["gross_paise"],
                "farmer_fee_paise": p["farmer_fee_paise"],
                "labour_paise": p["labour_paise"],
                "transport_paise": p["transport_paise"],
                "proceeds_before_recovery_paise": str(proceeds),
                "advance_ids": [aid for aid, _ in recs],
                "recovery_paise": str(recovery),
                "net_paise": str(proceeds - recovery),
            }
        )

    def total(key: str) -> str:
        return str(sum(int(x[key]) for x in lots))

    return {
        "lots": lots,
        "gross_paise": total("gross_paise"),
        "farmer_fee_paise": total("farmer_fee_paise"),
        "labour_paise": total("labour_paise"),
        "transport_paise": total("transport_paise"),
        "proceeds_before_recovery_paise": total("proceeds_before_recovery_paise"),
        "recovery_paise": total("recovery_paise"),
        "net_paise": total("net_paise"),
        "advance_remaining_paise": str(sum(amt for _, amt in remaining)),
        "farmer_payable_after_paise": str(payable),
    }


# ---------------------------------------------------------------- 1. farmer payable


async def farmer_payable(
    engine: AsyncEngine, actor: Actor, workspace_id: UUID, party_id: UUID | str, lot_id: UUID | str | None = None
) -> dict[str, Any]:
    """Farmer ko kitna dena hai. Settled: farmer_payable ledger balance (after payouts). Unsettled sold lots:
    provisional settlement (no posting) labelled as an estimate. Also unsold stock. lot_id narrows to one lot."""
    pid = _uuid(party_id)
    lid = _uuid(lot_id) if lot_id else None
    async with workspace_transaction(engine, actor, workspace_id) as (conn, ctx):
        party = await load_party(conn, pid) if pid else None
        if party is None or "farmer" not in party["roles"]:
            return _missing("Yeh kisaan nahi mila.", "That farmer was not found.")
        if lid is not None:
            lot = await fetch_one(conn, "SELECT farmer_id FROM lot WHERE id = :id", {"id": lid})
            if lot is None or lot["farmer_id"] != pid:
                return _missing("Is kisaan ka yeh lot nahi mila.", "That lot was not found for this farmer.")
        bal = (await party_balances(conn, pid))["balances"]
        payable = int(bal["farmer_payable_paise"])
        advance = int(bal["farmer_advance_paise"])
        prov = await provisional_settlement(conn, ctx, pid, lid)
        lot_rows = await fetch_all(
            conn,
            "SELECT id FROM lot WHERE farmer_id = :f" + (" AND id = :lot" if lid else ""),
            {"f": pid, "lot": lid},
        )
        stock = [r for r in await _stock(conn, [r["id"] for r in lot_rows]) if r["open"]]
        stock = [r for r in stock if Decimal(r["remaining"]) > 0]
        settled = await fetch_all(
            conn,
            f"""
            SELECT DISTINCT st.id, st.net_paise, st.business_date, st.created_at FROM settlement st
            JOIN settlement_item i ON i.settlement_id = st.id JOIN sale s ON s.id = i.sale_id
            WHERE st.farmer_id = :f AND {live("st")} {"AND s.lot_id = :lot" if lid else ""}
            ORDER BY st.created_at
            """,
            {"f": pid, "lot": lid},
        )

    name = party["display_name"]
    hi: list[str] = []
    en: list[str] = []
    owed = int(prov["farmer_payable_after_paise"]) if prov else payable
    adv_left = int(prov["advance_remaining_paise"]) if prov else advance
    if prov:
        sales = [s for x in prov["lots"] for s in x["sales"]]
        costs_hi = f"commission {inr(prov['farmer_fee_paise'])}, hamali {inr(prov['labour_paise'])}"
        costs_en = f"commission {inr(prov['farmer_fee_paise'])}, labour {inr(prov['labour_paise'])}"
        if int(prov["transport_paise"]):
            costs_hi += f", bhada {inr(prov['transport_paise'])}"
            costs_en += f", transport {inr(prov['transport_paise'])}"
        if int(prov["recovery_paise"]):
            costs_hi += f", advance kategi {inr(prov['recovery_paise'])}"
            costs_en += f", advance recovered {inr(prov['recovery_paise'])}"
        hi.append(
            f"Settle nahi hua — anumaan: bikri {_sales_expr(sales, True)} = {inr(prov['gross_paise'])}; {costs_hi}."
        )
        en.append(
            f"Not settled yet — estimate: sales {_sales_expr(sales, False)} = {inr(prov['gross_paise'])}; {costs_en}."
        )
        net = int(prov["net_paise"])
        if owed != net:
            hi.append(f"Is settlement se {inr(net)}; kul {_owe(name, owed, True)}.")
            en.append(f"This settlement nets {inr(net)}; in total {_owe(name, owed, False)}.")
        else:
            hi.append(f"{_cap(_owe(name, owed, True))}.")
            en.append(f"Net: {_owe(name, owed, False)}.")
    else:
        if lid and settled:
            hi.append(f"Yeh lot settle ho chuka (net {inr(int(settled[-1]['net_paise']))}).")
            en.append(f"This lot is settled (net {inr(int(settled[-1]['net_paise']))}).")
        elif not settled and not payable:
            hi.append("Abhi koi bikri settle ya darj nahi hai.")
            en.append("No sales are recorded or settled yet.")
        hi.append(f"Bhugtan ke baad {_owe(name, owed, True)}.")
        en.append(f"After payouts, {_owe(name, owed, False)}.")
    tail_hi: list[str] = []
    tail_en: list[str] = []
    if adv_left:
        tail_hi.append(f"advance baaki {inr(adv_left)}")
        tail_en.append(f"advance still outstanding {inr(adv_left)}")
    if stock:
        tail_hi.append("maal baaki " + ", ".join(f"{r['crop']} {_qty(r['remaining'], r['unit'], True)}" for r in stock))
        tail_en.append(
            "unsold stock " + ", ".join(f"{r['crop']} {_qty(r['remaining'], r['unit'], False)}" for r in stock)
        )
    if tail_hi:
        hi.append(_cap("; ".join(tail_hi)) + ".")
        en.append(_cap("; ".join(tail_en)) + ".")
    who = f"{name} ({party['short_ref']})"
    amounts: list[dict[str, Any]] = []
    facts: list[str] = []
    if prov:
        facts.append(
            f"{who}: sales NOT settled yet; figures below are a provisional settlement (estimate, not posted)."
        )
        for x in prov["lots"]:
            for sl in x["sales"]:
                facts.append(
                    f"Lot {x['lot_ref']} sale to {sl['buyer_name']}: {sl['quantity']} {sl['unit']} × "
                    f"{_rate(sl['rate_rupees'])} = {inr(sl['gross_paise'])}"
                )
            pre = f"lot_{x['lot_ref']}"
            amounts += [
                amount(f"{pre}.gross", f"Lot {x['lot_ref']} gross sales", x["gross_paise"]),
                amount(f"{pre}.commission", f"Lot {x['lot_ref']} farmer commission", x["farmer_fee_paise"]),
                amount(f"{pre}.labour", f"Lot {x['lot_ref']} labour (hamali)", x["labour_paise"]),
                amount(f"{pre}.transport", f"Lot {x['lot_ref']} transport", x["transport_paise"]),
                amount(f"{pre}.advance_recovery", f"Lot {x['lot_ref']} advance recovered", x["recovery_paise"]),
                amount(f"{pre}.net", f"Lot {x['lot_ref']} provisional net", x["net_paise"], "party", who),
            ]
        if len(prov["lots"]) > 1:
            amounts.append(
                amount("provisional.net", "Provisional net of all unsettled lots", prov["net_paise"], "party", who)
            )
    else:
        facts.append(f"{who}: no unsettled sales; the ledger balance is final.")
        for st in settled[-3:]:
            amounts.append(
                amount(
                    f"settlement_{st['business_date'].isoformat()}.net",
                    f"Settlement on {st['business_date'].isoformat()} net",
                    st["net_paise"],
                )
            )
    amounts.append(amount("owed", "Total owed after settlement and payouts", owed, "party", who))
    if adv_left:
        amounts.append(amount("advance_outstanding", "Advance still outstanding", -adv_left, "party", who))
    for r in stock:
        facts.append(f"Unsold stock lot {r['lot_ref']} {r['crop']}: {r['remaining']} {r['unit']}")
    return _out(
        hi,
        en,
        {
            "answer": "farmer_payable",
            "party": {"id": party["id"], "ref": party["short_ref"], "name": name},
            "lot_id": str(lid) if lid else None,
            "settled": prov is None,
            "farmer_payable_paise": str(payable),
            "farmer_advance_paise": str(advance),
            "owed_after_settlement_paise": str(owed),
            "advance_remaining_paise": str(adv_left),
            "provisional": prov,
            "settlements": [
                {
                    "settlement_id": str(s["id"]),
                    "net_paise": str(s["net_paise"]),
                    "date": s["business_date"].isoformat(),
                }
                for s in settled
            ],
            "unsold": [
                {"lot_ref": r["lot_ref"], "crop": r["crop"], "remaining": r["remaining"], "unit": r["unit"]}
                for r in stock
            ],
        },
        amounts,
        facts,
    )


# ---------------------------------------------------------------- 2. buyer due


async def buyer_due(
    engine: AsyncEngine, actor: Actor, workspace_id: UUID, party_id: UUID | str, recent: int = 3
) -> dict[str, Any]:
    """Buyer ka baaki: outstanding buyer_receivable (and fee-only brokerage due), plus recent sales and
    collections."""
    pid = _uuid(party_id)
    recent = max(1, min(int(recent), 10))
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        party = await load_party(conn, pid) if pid else None
        if party is None or "buyer" not in party["roles"]:
            return _missing("Yeh vyapari nahi mila.", "That buyer was not found.")
        bal = (await party_balances(conn, pid))["balances"]
        fee_due = await fetch_one(
            conn,
            "SELECT coalesce(sum(debit_paise - credit_paise), 0) AS b FROM journal_line "
            "WHERE account = 'fee_receivable' AND party_id = :p",
            {"p": pid},
        )
        sales = await fetch_all(
            conn,
            f"""
            SELECT s.effective_date, s.quantity, s.unit, s.rate_rupees, s.gross_paise, s.deal_mode, l.crop
            FROM sale s JOIN lot l ON l.id = s.lot_id
            WHERE s.buyer_id = :p AND {live("s")}
            ORDER BY s.effective_date DESC, s.created_at DESC, s.id DESC LIMIT :n
            """,
            {"p": pid, "n": recent},
        )
        collections = await fetch_all(
            conn,
            f"""
            SELECT p.effective_date, p.money_account, p.amount_paise FROM payment p
            WHERE p.party_id = :p AND p.kind = 'collection' AND {live("p")}
            ORDER BY p.effective_date DESC, p.created_at DESC, p.id DESC LIMIT :n
            """,
            {"p": pid, "n": recent},
        )
    name = party["display_name"]
    due = int(bal["buyer_receivable_paise"])
    fee = int(fee_due["b"]) if fee_due else 0
    credit = int(bal["party_credit_paise"])
    hi = [_owe(name, -due, True)]
    en = [_cap(_owe(name, -due, False))]
    if fee:
        hi[0] += f"; dalali baaki {inr(fee)}"
        en[0] += f"; brokerage due {inr(fee)}"
    if credit:
        hi[0] += f"; jama advance {inr(credit)}"
        en[0] += f"; unapplied credit {inr(credit)}"
    hi[0] += "."
    en[0] += "."

    def sale_line(s: dict[str, Any], is_hi: bool) -> str:
        qty = _qty(s["quantity"], s["unit"], is_hi)
        return f"{_d(s['effective_date'])} {s['crop']} {qty}×{_rate(s['rate_rupees'])}"

    def coll_line(c: dict[str, Any], is_hi: bool) -> str:
        mode = _MODE_HI.get(c["money_account"], c["money_account"]) if is_hi else c["money_account"]
        return f"{_d(c['effective_date'])} {inr(c['amount_paise'])} {mode}"

    if sales:
        hi.append("Haal ki bikri: " + ", ".join(sale_line(s, True) for s in sales) + ".")
        en.append("Recent sales: " + ", ".join(sale_line(s, False) for s in sales) + ".")
    if collections:
        hi.append("Haal ki vasooli: " + ", ".join(coll_line(c, True) for c in collections) + ".")
        en.append("Recent collections: " + ", ".join(coll_line(c, False) for c in collections) + ".")
    else:
        hi.append("Abhi tak koi vasooli darj nahi.")
        en.append("No collections recorded yet.")
    who = f"{name} ({party['short_ref']})"
    amounts = [amount("due", "Buyer due", -due, "party", who)]
    if fee:
        amounts.append(amount("brokerage_due", "Fee-only brokerage due", -fee, "party", who))
    if credit:
        amounts.append(amount("unapplied_credit", "Unapplied credit held for buyer", credit, "party", who))
    facts = [
        f"Sale {s['effective_date'].isoformat()} {s['crop']}: {format_qty(str(s['quantity']))} {s['unit']} × "
        f"{_rate(s['rate_rupees'])} = {inr(s['gross_paise'])}"
        for s in sales
    ] + [
        f"Collection {c['effective_date'].isoformat()}: {inr(c['amount_paise'])} by {c['money_account']}"
        for c in collections
    ]
    return _out(
        hi,
        en,
        {
            "answer": "buyer_due",
            "party": {"id": party["id"], "ref": party["short_ref"], "name": name},
            "buyer_receivable_paise": str(due),
            "fee_receivable_paise": str(fee),
            "party_credit_paise": str(credit),
            "recent_sales": [
                {
                    "date": s["effective_date"].isoformat(),
                    "crop": s["crop"],
                    "quantity": format_qty(str(s["quantity"])),
                    "unit": s["unit"],
                    "rate_rupees": str(s["rate_rupees"]),
                    "gross_paise": str(s["gross_paise"]),
                    "deal_mode": s["deal_mode"],
                }
                for s in sales
            ],
            "recent_collections": [
                {
                    "date": c["effective_date"].isoformat(),
                    "mode": c["money_account"],
                    "amount_paise": str(c["amount_paise"]),
                }
                for c in collections
            ],
        },
        amounts,
        facts,
    )


# ---------------------------------------------------------------- 3. lot status


async def find_lots(
    engine: AsyncEngine,
    actor: Actor,
    workspace_id: UUID,
    farmer_query: str | None = None,
    crop: str | None = None,
    lot_ref: str | None = None,
) -> list[dict[str, Any]]:
    """Lots of any status matching a farmer/crop/ref, newest first, for lot_status resolution."""
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        lots = await load_lots(conn, q=lot_ref or farmer_query or None, limit=50)
    if lot_ref:
        lots = [x for x in lots if x["short_ref"].lower() == lot_ref.strip().lower()]
    if crop and not lot_ref:
        want = crop.strip().lower()
        lots = [x for x in lots if want in x["crop"].lower()] or lots
    return [
        {
            "id": x["id"],
            "short_ref": x["short_ref"],
            "farmer": x["farmer"]["display_name"],
            "crop": x["crop"],
            "unit": x["unit"],
            "status": x["status"],
        }
        for x in lots[:10]
    ]


async def lot_status(engine: AsyncEngine, actor: Actor, workspace_id: UUID, lot_id: UUID | str) -> dict[str, Any]:
    """Lot ka haal: received/sold/returned/remaining, each sale, charges and settlement state."""
    lid = _uuid(lot_id)
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        lot = (
            await fetch_one(
                conn,
                "SELECT l.short_ref, l.crop, l.unit, l.status, p.display_name AS farmer FROM lot l "
                "JOIN party p ON p.id = l.farmer_id WHERE l.id = :id",
                {"id": lid},
            )
            if lid
            else None
        )
        if lot is None:
            return _missing("Yeh lot nahi mila.", "That lot was not found.")
        stock = (await _stock(conn, [lid]))[0]
        sales = await fetch_all(
            conn,
            f"""
            SELECT s.quantity, s.rate_rupees, s.gross_paise, s.deal_mode, s.effective_date, b.display_name AS buyer,
                   EXISTS (SELECT 1 FROM settlement_item i JOIN settlement st ON st.id = i.settlement_id
                           WHERE i.sale_id = s.id AND {live("st")}) AS settled
            FROM sale s JOIN party b ON b.id = s.buyer_id
            WHERE s.lot_id = :lot AND {live("s")} ORDER BY s.created_at, s.id
            """,
            {"lot": lid},
        )
        charges = await fetch_all(
            conn,
            f"SELECT category, payer, sum(amount_paise) AS amt FROM lot_charge c WHERE c.lot_id = :lot AND {live('c')} "
            "GROUP BY category, payer ORDER BY category, payer",
            {"lot": lid},
        )
        settlements = await fetch_all(
            conn,
            f"""
            SELECT DISTINCT st.id, st.net_paise, st.created_at FROM settlement st
            JOIN settlement_item i ON i.settlement_id = st.id JOIN sale s ON s.id = i.sale_id
            WHERE s.lot_id = :lot AND {live("st")} ORDER BY st.created_at
            """,
            {"lot": lid},
        )
    unit = lot["unit"]
    head = f"Lot {lot['short_ref']} {lot['farmer']} {lot['crop']}"
    hi = [
        f"{head}: aaya {_qty(stock['received'], unit, True)}, bika {format_qty(stock['sold'])}, "
        f"wapas {format_qty(stock['returned'])}, baaki {format_qty(stock['remaining'])}."
    ]
    en = [
        f"{head}: received {_qty(stock['received'], unit, False)}, sold {format_qty(stock['sold'])}, "
        f"returned {format_qty(stock['returned'])}, remaining {format_qty(stock['remaining'])}."
    ]
    if Decimal(stock["damaged"]):
        hi[0] = hi[0][:-1] + f", kharab {format_qty(stock['damaged'])}."
        en[0] = en[0][:-1] + f", damaged {format_qty(stock['damaged'])}."
    if sales:
        shown = sales[:4]
        more = len(sales) - len(shown)
        body = ", ".join(f"{s['buyer']} {format_qty(str(s['quantity']))}×{_rate(s['rate_rupees'])}" for s in shown)
        gross = sum(int(s["gross_paise"]) for s in sales)
        hi.append(f"Bikri: {body}{f' +{more} aur' if more else ''} = {inr(gross)}.")
        en.append(f"Sales: {body}{f' +{more} more' if more else ''} = {inr(gross)}.")
    else:
        hi.append("Abhi koi bikri nahi.")
        en.append("No sales yet.")
    farmer_costs = [(c["category"], int(c["amt"])) for c in charges if c["payer"] == "farmer" and int(c["amt"])]
    cost_hi = ", ".join(f"{'hamali' if k == 'labour' else 'bhada'} {inr(a)}" for k, a in farmer_costs) or "koi nahi"
    cost_en = ", ".join(f"{k} {inr(a)}" for k, a in farmer_costs) or "none"
    full = [s for s in sales if s["deal_mode"] == "full_settlement"]
    unsettled = [s for s in full if not s["settled"]]
    if settlements and not unsettled:
        state_hi = f"settle ho gaya (net {inr(sum(int(s['net_paise']) for s in settlements))})"
        state_en = f"settled (net {inr(sum(int(s['net_paise']) for s in settlements))})"
    elif unsettled:
        state_hi = f"{len(unsettled)} bikri settle baaki"
        state_en = f"{len(unsettled)} sale(s) not settled yet"
    else:
        state_hi, state_en = "settle karne ko kuch nahi", "nothing to settle yet"
    hi.append(f"Kisaan ka kharcha: {cost_hi}. Settlement: {state_hi}.")
    en.append(f"Farmer charges: {cost_en}. Settlement: {state_en}.")
    ref = lot["short_ref"]
    facts = [
        f"Lot {ref} ({lot['farmer']}, {lot['crop']}, status {lot['status']}): received {stock['received']} {unit}, "
        f"sold {stock['sold']}, returned {stock['returned']}, damaged {stock['damaged']}, "
        f"remaining {stock['remaining']} {unit}",
        f"Lot {ref} settlement: {state_en}",
    ] + [
        f"Lot {ref} sale to {s['buyer']}: {format_qty(str(s['quantity']))} {unit} × {_rate(s['rate_rupees'])} = "
        f"{inr(s['gross_paise'])} ({'settled' if s['settled'] else 'not settled'})"
        for s in sales
    ]
    amounts = [amount(f"lot_{ref}.gross", f"Lot {ref} gross sales", sum(int(s["gross_paise"]) for s in sales))]
    amounts += [
        amount(f"lot_{ref}.{c['category']}_{c['payer']}", f"Lot {ref} {c['category']} paid by {c['payer']}", c["amt"])
        for c in charges
    ]
    if settlements:
        amounts.append(
            amount(f"lot_{ref}.settled_net", f"Lot {ref} settled net", sum(int(s["net_paise"]) for s in settlements))
        )
    return _out(
        hi,
        en,
        {
            "answer": "lot_status",
            "lot": {
                "id": str(lid),
                "ref": lot["short_ref"],
                "crop": lot["crop"],
                "unit": unit,
                "status": lot["status"],
            },
            "farmer": lot["farmer"],
            "quantities": {k: stock[k] for k in ("received", "sold", "returned", "damaged", "adjustment", "remaining")},
            "sales": [
                {
                    "buyer": s["buyer"],
                    "quantity": format_qty(str(s["quantity"])),
                    "rate_rupees": str(s["rate_rupees"]),
                    "gross_paise": str(s["gross_paise"]),
                    "deal_mode": s["deal_mode"],
                    "date": s["effective_date"].isoformat(),
                    "settled": s["settled"],
                }
                for s in sales
            ],
            "charges": [
                {"category": c["category"], "payer": c["payer"], "amount_paise": str(c["amt"])} for c in charges
            ],
            "settled": bool(settlements) and not unsettled,
            "unsettled_sales": len(unsettled),
            "settlements": [{"settlement_id": str(s["id"]), "net_paise": str(s["net_paise"])} for s in settlements],
        },
        amounts,
        facts,
    )


# ---------------------------------------------------------------- 4. day summary


def _sum_modes(block: dict[str, str]) -> int:
    return sum(int(v) for v in block.values())


async def day_numbers(conn: AsyncConnection, d: date) -> dict[str, Any]:
    """The day's figures from reports.day_summary (single source) plus arrivals by unit. Scoped conn."""
    rep = await reports.day_summary(conn, d)
    arrivals = await fetch_all(
        conn,
        """
        SELECT a.unit, count(*) AS n,
               sum(a.quantity - coalesce((SELECT sum(m.quantity) FROM quantity_movement m
                                          WHERE m.arrival_id = a.id AND m.movement_type = 'amend_out'), 0)) AS q
        FROM arrival a JOIN business_event e ON e.id = a.business_event_id
        WHERE e.effective_date = :d GROUP BY a.unit ORDER BY a.unit
        """,
        {"d": d},
    )
    full, fee_only = rep["sales"]["full_settlement"], rep["sales"]["fee_only"]
    inflow = sum(int(m["inflow_paise"]) for m in rep["money_by_account"].values())
    outflow = sum(int(m["outflow_paise"]) for m in rep["money_by_account"].values())
    return {
        "business_date": d.isoformat(),
        "arrivals": {
            "count": sum(int(a["n"]) for a in arrivals),
            "by_unit": {a["unit"]: format_qty(str(a["q"])) for a in arrivals},
        },
        "sales_count": int(full["count"]) + int(fee_only["count"]),
        "sales_value_paise": str(int(full["gross_paise"]) + int(fee_only["gross_paise"])),
        "fee_only_value_paise": fee_only["gross_paise"],
        "collected_paise": str(_sum_modes(rep["collections_by_mode"])),
        "paid_out_paise": str(_sum_modes(rep["payouts_by_mode"])),
        "advances_paise": str(_sum_modes(rep["advances_by_mode"])),
        "costs_paise": str(_sum_modes(rep["cost_payments_by_mode"])),
        "commission_paise": rep["commission_accrued_paise"],
        "money_in_paise": str(inflow),
        "money_out_paise": str(outflow),
        "net_movement_paise": str(inflow - outflow),
        "money_by_mode": rep["money_by_account"],
        "pending_drafts": rep["excluded"]["pending_drafts"],
    }


def day_amounts(n: dict[str, Any]) -> list[dict[str, Any]]:
    d = n["business_date"]
    return [
        amount("day.sales_value", f"Sales value {d} ({n['sales_count']} sales)", n["sales_value_paise"]),
        amount("day.collected", f"Collected from buyers {d}", n["collected_paise"]),
        amount("day.paid_out", f"Paid out to farmers {d}", n["paid_out_paise"]),
        amount("day.advances", f"Advances given {d}", n["advances_paise"]),
        amount("day.costs", f"Costs paid (labour/transport) {d}", n["costs_paise"]),
        amount("day.commission", f"Commission earned {d}", n["commission_paise"]),
        amount("day.money_in", f"Money in {d}", n["money_in_paise"]),
        amount("day.money_out", f"Money out {d}", n["money_out_paise"]),
        amount("day.net_movement", f"Net money movement {d}", n["net_movement_paise"], "flow"),
    ]


async def day_summary(
    engine: AsyncEngine, actor: Actor, workspace_id: UUID, business_date: date | str | None = None
) -> dict[str, Any]:
    """Din ka hisaab from reports.day_summary plus the day's arrivals. Needs view_reports."""
    try:
        d = date.fromisoformat(business_date) if isinstance(business_date, str) else (business_date or today_kolkata())
    except ValueError:
        return _missing("Tareekh samajh nahi aayi.", "I could not read that date.")
    async with workspace_transaction(engine, actor, workspace_id) as (conn, ctx):
        if "view_reports" not in ctx.capabilities:
            return _refusal("view_reports")
        n = await day_numbers(conn, d)
    sales_value, collected, paid = int(n["sales_value_paise"]), int(n["collected_paise"]), int(n["paid_out_paise"])
    advances, costs, commission_paise = int(n["advances_paise"]), int(n["costs_paise"]), int(n["commission_paise"])
    inflow, outflow, net = int(n["money_in_paise"]), int(n["money_out_paise"]), int(n["net_movement_paise"])
    n_arr, n_sales = n["arrivals"]["count"], n["sales_count"]
    arr_hi = ", ".join(_qty(q, u, True) for u, q in n["arrivals"]["by_unit"].items())
    arr_en = ", ".join(_qty(q, u, False) for u, q in n["arrivals"]["by_unit"].items())
    paid_hi = f"kisaan bhugtan {inr(paid)}" + (f", advance {inr(advances)}" if advances else "")
    paid_en = f"paid to farmers {inr(paid)}" + (f", advances {inr(advances)}" if advances else "")
    dir_hi = "aaya" if net >= 0 else "gaya"
    dir_en = "in" if net >= 0 else "out"
    hi = [
        f"{_d(d)}: {n_arr} aamad" + (f" ({arr_hi})" if arr_hi else "") + f"; {n_sales} bikri {inr(sales_value)}.",
        f"Vasooli {inr(collected)}, {paid_hi}, kharcha {inr(costs)}, commission {inr(commission_paise)}.",
        f"Galla: {inr(inflow)} aaya, {inr(outflow)} gaya — shuddh {inr(net)} {dir_hi}.",
    ]
    en = [
        f"{_d(d)}: {n_arr} arrival(s)"
        + (f" ({arr_en})" if arr_en else "")
        + f"; {n_sales} sale(s) worth {inr(sales_value)}.",
        f"Collected {inr(collected)}, {paid_en}, costs {inr(costs)}, commission {inr(commission_paise)}.",
        f"Money: {inr(inflow)} in, {inr(outflow)} out — net {inr(net)} {dir_en}.",
    ]
    facts = [f"Arrivals {d.isoformat()}: {n_arr}" + (f" ({arr_en})" if arr_en else "")]
    if n["pending_drafts"]:
        facts.append(f"{n['pending_drafts']} unconfirmed draft(s) are not included in these figures.")
    return _out(hi, en, {"answer": "day_summary", **n}, day_amounts(n), facts)


# ---------------------------------------------------------------- 5. commission


def period_range(period: str, today: date | None = None) -> tuple[date, date]:
    end = today or today_kolkata()
    if period == "week":
        return end - timedelta(days=end.weekday()), end
    if period == "month":
        return end.replace(day=1), end
    return end, end


async def commission(engine: AsyncEngine, actor: Actor, workspace_id: UUID, period: str = "today") -> dict[str, Any]:
    """Commission earned (posted commission income) for today, this week (Mon..today) or this month."""
    if period not in PERIODS:
        return _missing("Aaj, is hafte ya is mahine — kaunsa samay?", "Say today, this week or this month.")
    start, end = period_range(period)
    async with workspace_transaction(engine, actor, workspace_id) as (conn, ctx):
        if "view_reports" not in ctx.capabilities:
            return _refusal("view_reports")
        rep = await reports.commission_report(conn, start, end)
    total = int(rep["posted_commission_income_paise"])
    farmer = sum(int(d["farmer_commission_paise"]) for d in rep["days"])
    buyer = sum(int(d["buyer_commission_paise"]) for d in rep["days"])
    label_hi = {
        "today": "Aaj",
        "week": f"Is hafte ({_d(start)}–{_d(end)})",
        "month": f"Is mahine ({_d(start)}–{_d(end)})",
    }
    label_en = {
        "today": "Today",
        "week": f"This week ({_d(start)}–{_d(end)})",
        "month": f"This month ({_d(start)}–{_d(end)})",
    }
    word_hi = "commission" if total >= 0 else "commission ulta (kami)"
    word_en = "commission earned" if total >= 0 else "commission reversed (net reduction)"
    hi = [f"{label_hi[period]} ka {word_hi} {inr(total)}."]
    en = [f"{label_en[period]}: {word_en} {inr(total)}."]
    if farmer >= 0 and buyer >= 0 and (farmer or buyer):
        hi.append(f"Kisaan se {inr(farmer)}, vyapari se {inr(buyer)}.")
        en.append(f"From farmers {inr(farmer)}, from buyers {inr(buyer)}.")
    return _out(
        hi,
        en,
        {
            "answer": "commission",
            "period": period,
            "from": start.isoformat(),
            "to": end.isoformat(),
            "commission_paise": str(total),
            "farmer_side_paise": str(farmer),
            "buyer_side_paise": str(buyer),
        },
        [
            amount("commission.total", f"Commission earned {start.isoformat()} to {end.isoformat()}", total),
            amount("commission.farmer_side", "Commission from farmers", farmer),
            amount("commission.buyer_side", "Commission from buyers", buyer),
        ],
        ["Commission for this period is a net reversal (reduction), not earnings."] if total < 0 else [],
    )


# ---------------------------------------------------------------- 6. cash position


async def cash_position(
    engine: AsyncEngine, actor: Actor, workspace_id: UUID, business_date: date | str | None = None
) -> dict[str, Any]:
    """Aaj galle mein kitna aaya/gaya, by cash/upi/bank, from reports.cash_position. Needs view_reports."""
    try:
        d = date.fromisoformat(business_date) if isinstance(business_date, str) else (business_date or today_kolkata())
    except ValueError:
        return _missing("Tareekh samajh nahi aayi.", "I could not read that date.")
    async with workspace_transaction(engine, actor, workspace_id) as (conn, ctx):
        if "view_reports" not in ctx.capabilities:
            return _refusal("view_reports")
        rep = await reports.cash_position(conn, d)
    accts = rep["accounts"]
    inflow = sum(int(a["inflow_paise"]) for a in accts.values())
    outflow = sum(int(a["outflow_paise"]) for a in accts.values())
    net = inflow - outflow

    def modes(key: str, hi: bool) -> str:
        parts = [
            f"{_MODE_HI[m] if hi else m} {inr(accts[m][key])}" for m in reports.MONEY_ACCOUNTS if int(accts[m][key])
        ]
        return f" ({', '.join(parts)})" if parts else ""

    day_hi = "Aaj" if d == today_kolkata() else _d(d)
    day_en = "Today" if d == today_kolkata() else _d(d)
    hi = [
        f"{day_hi} aaya {inr(inflow)}{modes('inflow_paise', True)}, gaya {inr(outflow)}{modes('outflow_paise', True)}.",
        f"Shuddh {inr(net)} {'aaya' if net >= 0 else 'gaya'}.",
    ]
    en = [
        f"{day_en} in {inr(inflow)}{modes('inflow_paise', False)}, out {inr(outflow)}{modes('outflow_paise', False)}.",
        f"Net {inr(net)} {'in' if net >= 0 else 'out'}.",
    ]
    if rep["opening_incomplete"]:
        hi.append("Opening nakad darj nahi hai — yeh sirf aaj ki halchal hai.")
        en.append("Opening cash is not verified — these are the day's movements only.")
    else:
        pos = int(accts["cash"]["position_paise"])
        hi.append(f"Galle mein nakad {inr(pos)}" + (" (kam/ulta)." if pos < 0 else "."))
        en.append(f"Cash in hand {inr(pos)}" + (" (negative)." if pos < 0 else "."))
    return _out(
        hi,
        en,
        {
            "answer": "cash_position",
            "date": d.isoformat(),
            "money_in_paise": str(inflow),
            "money_out_paise": str(outflow),
            "net_movement_paise": str(net),
            "by_mode": {
                m: {"inflow_paise": accts[m]["inflow_paise"], "outflow_paise": accts[m]["outflow_paise"]}
                for m in reports.MONEY_ACCOUNTS
            },
            "opening_incomplete": rep["opening_incomplete"],
            "cash_in_hand_paise": None if rep["opening_incomplete"] else accts["cash"]["position_paise"],
        },
        [amount("cash.money_in", f"Money in {d.isoformat()}", inflow)]
        + [amount(f"cash.in.{m}", f"Money in by {m}", accts[m]["inflow_paise"]) for m in reports.MONEY_ACCOUNTS]
        + [amount("cash.money_out", f"Money out {d.isoformat()}", outflow)]
        + [amount(f"cash.out.{m}", f"Money out by {m}", accts[m]["outflow_paise"]) for m in reports.MONEY_ACCOUNTS]
        + [amount("cash.net", f"Net money movement {d.isoformat()}", net, "flow")]
        + (
            []
            if rep["opening_incomplete"]
            else [amount("cash.in_hand", "Cash in hand", accts["cash"]["position_paise"])]
        ),
        ["Opening cash is not verified; figures are the day's movements only."] if rep["opening_incomplete"] else [],
    )


# ---------------------------------------------------------------- 7. party statement


async def party_statement_summary(
    engine: AsyncEngine, actor: Actor, workspace_id: UUID, party_id: UUID | str, days: int = 7
) -> dict[str, Any]:
    """Short khata for the last `days` business days (effective dates): opening position, naam (debits to the
    party) and jama (credits to the party) netted per journal, closing position."""
    pid = _uuid(party_id)
    days = max(1, min(int(days), 366))
    end = today_kolkata()
    start = end - timedelta(days=days - 1)
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        party = await load_party(conn, pid) if pid else None
        if party is None:
            return _missing("Yeh party nahi mili.", "That party was not found.")
        rows = await fetch_all(
            conn,
            """
            SELECT j.id, j.effective_date, sum(jl.credit_paise - jl.debit_paise) AS net
            FROM journal_line jl JOIN journal j ON j.id = jl.journal_id
            WHERE jl.party_id = :p AND jl.account = ANY(:accts) AND j.effective_date <= :e
            GROUP BY j.id, j.effective_date
            """,
            {"p": pid, "accts": list(_PARTY_ACCOUNTS), "e": end},
        )
    opening = sum(int(r["net"]) for r in rows if r["effective_date"] < start)
    window = [int(r["net"]) for r in rows if r["effective_date"] >= start]
    jama = sum(n for n in window if n > 0)
    naam = -sum(n for n in window if n < 0)
    closing = opening + jama - naam
    name = party["display_name"]
    entries = "entry" if len(window) == 1 else "entries"
    span_hi = f"Pichhle {days} din ({_d(start)}–{_d(end)})"
    span_en = f"the last {days} day(s) ({_d(start)}–{_d(end)})"
    hi = [
        f"{span_hi} se pehle: {_owe(name, opening, True)}.",
        f"Is beech naam {inr(naam)}, jama {inr(jama)} ({len(window)} entry).",
        f"Ab {_owe(name, closing, True)}.",
    ]
    en = [
        f"Before {span_en}: {_owe(name, opening, False)}.",
        f"In this period debits {inr(naam)}, credits {inr(jama)} ({len(window)} {entries}).",
        f"Now {_owe(name, closing, False)}.",
    ]
    return _out(
        hi,
        en,
        {
            "answer": "party_statement_summary",
            "party": {"id": party["id"], "ref": party["short_ref"], "name": name},
            "from": start.isoformat(),
            "to": end.isoformat(),
            "opening_paise": str(opening),
            "debits_paise": str(naam),
            "credits_paise": str(jama),
            "closing_paise": str(closing),
            "entries": len(window),
            "sign": "positive = business owes the party; negative = party owes the business",
        },
        [
            amount("statement.opening", f"Position before {start.isoformat()}", opening, "party", name),
            amount("statement.debits", f"Debits to {name} {start.isoformat()} to {end.isoformat()}", naam),
            amount("statement.credits", f"Credits to {name} {start.isoformat()} to {end.isoformat()}", jama),
            amount("statement.closing", f"Position on {end.isoformat()}", closing, "party", name),
        ],
        [f"{len(window)} {entries} for {name} ({party['short_ref']}) from {start.isoformat()} to {end.isoformat()}"],
    )


# ---------------------------------------------------------------- per-turn business context


def _position(br: int, fp: int, fa: int, pc: int, fr: int) -> int:
    """Net party position, positive = the business owes the party (party sub-ledger accounts only)."""
    return fp + pc - br - fa - fr


def _jsize(obj: Any) -> int:
    return len(json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str))


_BAL_WORDS = {
    "farmer_payable_paise": "payable",
    "advance_outstanding_paise": "advance",
    "buyer_due_paise": "due",
    "unapplied_credit_paise": "credit",
    "brokerage_due_paise": "brokerage due",
}


def render_snapshot(snap: dict[str, Any]) -> str:
    """Compact text rendering of a snapshot for the model prompt. Same numbers as the dict."""
    b, st = snap["business"], snap["settings"]
    conv = ", ".join(f"1 {c['from_unit']} = {c['factor']} {c['to_unit']}" for c in st["conversions"])
    lines = [
        f"BUSINESS CONTEXT (server-computed, read-only). Business date {snap['business_date']} (Asia/Kolkata).",
        f"Business: {b['name']} ({b['configuration']}{', SAMPLE' if b['is_sample'] else ''}). "
        f"Your role: {snap['role']}; permissions: {', '.join(snap['capabilities'])}.",
        "Charge rules: " + json.dumps(st["charges"], ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        f"Units: {', '.join(st['units'])}. Conversions: {conv or 'none recorded (never assume one)'}.",
        f"PARTIES ({snap['shown']['parties']} of {snap['totals']['parties']}, most recent first; "
        "position to_pay = business pays them, to_receive = they pay the business):",
    ]
    for p in snap["parties"]:
        names = p["name"] + (f" / {p['original_script_name']}" if p.get("original_script_name") else "")
        aka = f" aka {', '.join(p['aliases'])}" if p.get("aliases") else ""
        loc = f" {p['locality']}" if p.get("locality") else ""
        pos = p["position"]
        pos_txt = "nil" if pos["direction"] == "nil" else f"{pos['display']} {pos['direction']}"
        bal = ", ".join(f"{_BAL_WORDS[k]} {inr(v)}" for k, v in p.get("balances", {}).items())
        lines.append(
            f"- {p['ref']} {names}{aka} [{'/'.join(p['roles'])}]{loc}: {pos_txt}" + (f" ({bal})" if bal else "")
        )
    lines.append(f"OPEN LOTS ({snap['shown']['open_lots']} of {snap['totals']['open_lots']}, newest first):")
    for lot in snap["open_lots"]:
        u = lot["unit"]
        sales = ", ".join(f"{s['buyer']} {s['qty']}@₹{s['rate_rupees']}" for s in lot["sales"]) or "none"
        if lot.get("older_sales_not_shown"):
            sales += f" (+{lot['older_sales_not_shown']} older)"
        costs = ", ".join(
            f"{k.removesuffix('_paise').replace('_', ' paid by ')} {inr(v)}" for k, v in lot["costs"].items()
        )
        state = "settled" if lot["settled"] else f"{lot['unsettled_sales']} unsettled sale(s)"
        lines.append(
            f"- {lot['ref']} {lot['farmer']} ({lot['farmer_ref']}) {lot['crop']}: received {lot['received']} {u}, "
            f"sold {lot['sold']}, returned {lot['returned']}, available {lot['available']} {u}; sales {sales}; "
            f"gross {inr(lot['gross_paise'])}; costs {costs or 'none'}; {state}"
        )
    t = snap["today"]
    if t.get("refused"):
        lines.append(f"TODAY {t['business_date']}: business totals hidden (needs view_reports).")
    else:
        arr = ", ".join(f"{q} {u}" for u, q in t["arrivals"]["by_unit"].items())
        net = int(t["net_movement_paise"])
        lines.append(
            f"TODAY {t['business_date']}: {t['arrivals']['count']} arrival(s){f' ({arr})' if arr else ''}; "
            f"{t['sales_count']} sale(s) {inr(t['sales_value_paise'])}; collected {inr(t['collected_paise'])}; "
            f"paid out {inr(t['paid_out_paise'])}; advances {inr(t['advances_paise'])}; costs {inr(t['costs_paise'])}; "
            f"commission {inr(t['commission_paise'])}; money in {inr(t['money_in_paise'])}, out "
            f"{inr(t['money_out_paise'])}, net {inr(net)} {'in' if net >= 0 else 'out'}"
            + (f"; {t['pending_drafts']} unconfirmed draft(s) excluded" if t["pending_drafts"] else "")
            + "."
        )
    lines.append("Use the tools for anything not shown and for every calculation.")
    return "\n".join(lines)


async def _snapshot(conn: AsyncConnection, ctx: WorkspaceContext, limit: int, max_chars: int) -> dict[str, Any]:
    ws = await fetch_one(
        conn, "SELECT business_name, configuration, charges FROM workspace WHERE id = :id", {"id": ctx.workspace_id}
    )
    assert ws is not None
    conversions = await fetch_all(
        conn,
        """
        SELECT DISTINCT ON (from_unit, to_unit) from_unit, to_unit, factor, version FROM unit_conversion
        ORDER BY from_unit, to_unit, version DESC
        """,
    )
    party_rows = await fetch_all(
        conn,
        """
        SELECT p.id, p.short_ref, p.display_name, p.original_script_name, p.locality,
          array(SELECT r.role FROM party_role r WHERE r.party_id = p.id ORDER BY r.role) AS roles,
          array(SELECT a.alias FROM party_alias a WHERE a.party_id = p.id ORDER BY a.alias) AS aliases,
          coalesce(sum(l.debit_paise - l.credit_paise) FILTER (WHERE l.account = 'buyer_receivable'), 0) AS br,
          coalesce(sum(l.credit_paise - l.debit_paise) FILTER (WHERE l.account = 'farmer_payable'), 0) AS fp,
          coalesce(sum(l.debit_paise - l.credit_paise) FILTER (WHERE l.account = 'farmer_advance_receivable'), 0)
            AS fa,
          coalesce(sum(l.credit_paise - l.debit_paise) FILTER (WHERE l.account = 'party_credit'), 0) AS pc,
          coalesce(sum(l.debit_paise - l.credit_paise) FILTER (WHERE l.account = 'fee_receivable'), 0) AS fr,
          greatest(p.created_at, max(j.posted_at)) AS last_active
        FROM party p
        LEFT JOIN (journal_line l JOIN journal j ON j.id = l.journal_id) ON l.party_id = p.id
        WHERE NOT EXISTS (SELECT 1 FROM party_merge m WHERE m.source_party_id = p.id)
        GROUP BY p.id
        ORDER BY last_active DESC, p.short_ref
        """,
    )
    parties = []
    for r in party_rows[:limit]:
        br, fp, fa, pc, fr = (int(r[k]) for k in ("br", "fp", "fa", "pc", "fr"))
        pos = amount("position", "position", _position(br, fp, fa, pc, fr), "party")
        item: dict[str, Any] = {
            "ref": r["short_ref"],
            "name": r["display_name"],
            "roles": list(r["roles"]),
            "position": {k: pos[k] for k in ("paise", "display", "direction")},
        }
        if r["original_script_name"]:
            item["original_script_name"] = r["original_script_name"]
        aliases = [a for a in r["aliases"] if a not in (r["display_name"], r["original_script_name"])]
        if aliases:
            item["aliases"] = aliases
        if r["locality"]:
            item["locality"] = r["locality"]
        bal = {
            "farmer_payable_paise": fp,
            "advance_outstanding_paise": fa,
            "buyer_due_paise": br,
            "unapplied_credit_paise": pc,
            "brokerage_due_paise": fr,
        }
        nonzero = {k: str(v) for k, v in bal.items() if v}
        if nonzero:
            item["balances"] = nonzero
        parties.append(item)

    open_filter = "status IN ('open', 'ready_to_close')"
    lot_ids = [
        r["id"]
        for r in await fetch_all(
            conn, f"SELECT id FROM lot WHERE {open_filter} ORDER BY created_at DESC, id LIMIT :n", {"n": limit}
        )
    ]
    n_open = await fetch_one(conn, f"SELECT count(*) AS n FROM lot WHERE {open_filter}")
    stock = {r["lot_id"]: r for r in await _stock(conn, lot_ids)}
    sales = await fetch_all(
        conn,
        f"""
        SELECT s.lot_id, b.display_name AS buyer, s.quantity, s.rate_rupees, s.gross_paise, s.deal_mode,
               EXISTS (SELECT 1 FROM settlement_item i JOIN settlement st ON st.id = i.settlement_id
                       WHERE i.sale_id = s.id AND {live("st")}) AS settled
        FROM sale s JOIN party b ON b.id = s.buyer_id
        WHERE s.lot_id = ANY(:ids) AND {live("s")} ORDER BY s.created_at, s.id
        """,
        {"ids": lot_ids},
    )
    charges = await fetch_all(
        conn,
        f"SELECT lot_id, category, payer, sum(amount_paise) AS amt FROM lot_charge c "
        f"WHERE c.lot_id = ANY(:ids) AND {live('c')} GROUP BY lot_id, category, payer ORDER BY category, payer",
        {"ids": lot_ids},
    )
    lots = []
    for lid in lot_ids:
        r = stock.get(str(lid))
        if r is None:
            continue
        mine = [s for s in sales if s["lot_id"] == lid]
        full = [s for s in mine if s["deal_mode"] == "full_settlement"]
        item = {
            "ref": r["lot_ref"],
            "farmer": r["farmer_name"],
            "farmer_ref": r["farmer_ref"],
            "crop": r["crop"],
            "unit": r["unit"],
            "status": r["status"],
            "received": r["received"],
            "sold": r["sold"],
            "returned": r["returned"],
            "available": r["remaining"],
            "gross_paise": str(sum(int(s["gross_paise"]) for s in mine)),
            "sales": [
                {
                    "buyer": s["buyer"],
                    "qty": format_qty(str(s["quantity"])),
                    "rate_rupees": format_qty(str(s["rate_rupees"])),
                    "gross_paise": str(s["gross_paise"]),
                }
                for s in mine[-6:]
            ],
            "costs": {
                f"{c['category']}_{c['payer']}_paise": str(c["amt"])
                for c in charges
                if c["lot_id"] == lid and int(c["amt"])
            },
            "unsettled_sales": sum(1 for s in full if not s["settled"]),
            "settled": bool(full) and all(s["settled"] for s in full),
        }
        if len(mine) > 6:
            item["older_sales_not_shown"] = len(mine) - 6
        lots.append(item)

    today = today_kolkata()
    if "view_reports" in ctx.capabilities:
        today_block: dict[str, Any] = await day_numbers(conn, today)
        today_block.pop("money_by_mode", None)
    else:
        today_block = {"business_date": today.isoformat(), "refused": "view_reports"}
    snap: dict[str, Any] = {
        "business_date": today.isoformat(),
        "business": {"name": ws["business_name"], "configuration": ws["configuration"], "is_sample": ctx.is_sample},
        "settings": {
            "charges": ws["charges"],
            "units": sorted(UNITS),
            "conversions": [
                {
                    "from_unit": c["from_unit"],
                    "to_unit": c["to_unit"],
                    "factor": format_qty(str(c["factor"])),
                    "version": c["version"],
                }
                for c in conversions
            ],
        },
        "role": ctx.role_preset,
        "capabilities": sorted(ctx.capabilities),
        "parties": parties,
        "open_lots": lots,
        "today": today_block,
        "totals": {"parties": len(party_rows), "open_lots": int(n_open["n"]) if n_open else 0},
        "shown": {},
    }

    def fits() -> bool:
        snap["shown"] = {"parties": len(snap["parties"]), "open_lots": len(snap["open_lots"])}
        return _jsize(snap) <= max_chars and len(render_snapshot(snap)) <= max_chars

    while not fits() and (snap["parties"] or snap["open_lots"]):
        longer = "parties" if len(snap["parties"]) >= len(snap["open_lots"]) else "open_lots"
        snap[longer].pop()
    snap["text"] = render_snapshot(snap)
    return snap


async def snapshot(
    conn_or_engine: AsyncConnection | AsyncEngine,
    actor: Actor,
    workspace_id: UUID,
    limit: int = 25,
    *,
    max_chars: int = 20000,
) -> dict[str, Any]:
    """Compact business context injected into every model turn (D42).

    Returns a JSON-safe dict: business_date, business, settings (charge rules incl. commission %, labour and
    transport basis/payer, units, recorded conversions), role, capabilities, parties (the `limit` most recently
    active: ref, name, original script, aliases, roles, position {paise, display, direction}, non-zero
    balances), open_lots (the `limit` newest: farmer, crop, unit, received/sold/returned/available, last 6 sales
    with rates, gross, costs, settled state), today (day figures, or refused without view_reports), totals,
    shown, and "text": a compact rendering for the prompt. Lists are trimmed oldest-first until both the dict
    (excluding text) and the text fit in `max_chars` (~6k tokens). Refs only, never internal ids.

    Pass an engine (opens its own scoped transaction) or a connection already inside the caller's
    transaction (membership is re-verified and the workspace scope re-applied on it)."""
    if isinstance(actor, UUID) and isinstance(workspace_id, Actor):  # tolerate (conn, workspace_id, actor)
        actor, workspace_id = workspace_id, actor
    limit = max(1, min(int(limit), 100))
    if isinstance(conn_or_engine, AsyncEngine):
        async with workspace_transaction(conn_or_engine, actor, workspace_id) as (conn, ctx):
            return await _snapshot(conn, ctx, limit, max_chars)
    ctx = await resolve_membership(conn_or_engine, actor, workspace_id)
    return await _snapshot(conn_or_engine, ctx, limit, max_chars)


__all__ = [
    "amount",
    "buyer_due",
    "cash_position",
    "commission",
    "day_amounts",
    "day_numbers",
    "day_summary",
    "fact",
    "farmer_payable",
    "find_lots",
    "inr",
    "lot_status",
    "party_statement_summary",
    "period_range",
    "provisional_settlement",
    "render_snapshot",
    "snapshot",
]
