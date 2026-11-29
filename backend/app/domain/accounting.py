"""Pure money rules and posted-data read models for sales, payments and settlements.

Lock order for every money confirmation (documented, deterministic):
  1. lot rows, ascending id, FOR UPDATE
  2. party rows, ascending id, FOR UPDATE
The party row lock guards that party's receivables, allocations, party credit, payable and advances,
so competing collections, payouts, advances and settlements for one party serialize on it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection

from app.db import execute, fetch_all, fetch_one
from app.domain.values import dec_str, iso_z

MONEY_ACCOUNTS = ("cash", "upi", "bank")
_AVAIL = "sum(CASE WHEN m.movement_type IN ('received', 'amend_in') THEN m.quantity ELSE -m.quantity END)"


def live(alias: str) -> str:
    """SQL predicate: the row's business event has not been reversed by an amendment."""
    return f"NOT EXISTS (SELECT 1 FROM money_reversal mr WHERE mr.original_event_id = {alias}.business_event_id)"


def cumulative_fee_paise(cumulative_gross_paise: int, percent: Decimal) -> int:
    """Fee on the cumulative eligible lot gross, ROUND_HALF_UP to whole rupees, returned in paise."""
    if cumulative_gross_paise <= 0 or percent <= 0:
        return 0
    rupees = (Decimal(cumulative_gross_paise) * percent / Decimal(10000)).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return int(rupees) * 100


def fee_delta_paise(previous_gross_paise: int, line_gross_paise: int, percent: Decimal) -> int:
    return cumulative_fee_paise(previous_gross_paise + line_gross_paise, percent) - cumulative_fee_paise(
        previous_gross_paise, percent
    )


def charge_share_paise(total_paise: int, sold_quantity: Decimal, received_quantity: Decimal) -> int:
    """Cumulative buyer share of a lot charge: total x sold/received, ROUND_HALF_UP to paise, capped at total."""
    if total_paise <= 0 or received_quantity <= 0:
        return 0
    if sold_quantity >= received_quantity:
        return total_paise
    return int((Decimal(total_paise) * sold_quantity / received_quantity).quantize(Decimal(1), rounding=ROUND_HALF_UP))


@dataclass(frozen=True)
class Debt:
    debt_id: str
    debt_type: str
    account: str
    effective_date: date
    created_at: Any
    amount_paise: int
    outstanding_paise: int
    label: str


def fifo_allocate(debts: list[Debt], amount_paise: int) -> tuple[list[tuple[Debt, int]], int]:
    """Oldest eligible debt first. Returns (allocations, unapplied excess)."""
    remaining = amount_paise
    out: list[tuple[Debt, int]] = []
    for d in debts:
        if remaining <= 0:
            break
        take = min(d.outstanding_paise, remaining)
        if take > 0:
            out.append((d, take))
            remaining -= take
    return out, remaining


def recovery_cap(proceeds_paise: int, payable_balance_paise: int) -> int:
    """Advance recovery can use only positive available proceeds that are still payable to the farmer."""
    return max(0, min(proceeds_paise, payable_balance_paise))


def plan_recovery(advances: list[tuple[str, int]], cap_paise: int) -> list[tuple[str, int]]:
    """Recover selected advances in the given order, each up to its outstanding amount, never above the cap."""
    remaining = cap_paise
    out: list[tuple[str, int]] = []
    for advance_id, outstanding in advances:
        if remaining <= 0:
            break
        take = min(outstanding, remaining)
        if take > 0:
            out.append((advance_id, take))
            remaining -= take
    return out


# ---------------------------------------------------------------- locks


async def lock_lots(conn: AsyncConnection, lot_ids: list[UUID]) -> None:
    for lot_id in sorted(set(lot_ids), key=str):
        await execute(conn, "SELECT id FROM lot WHERE id = :id FOR UPDATE", {"id": lot_id})


async def lock_parties(conn: AsyncConnection, party_ids: list[UUID]) -> None:
    for pid in sorted(set(party_ids), key=str):
        await execute(conn, "SELECT id FROM party WHERE id = :id FOR UPDATE", {"id": pid})


# ---------------------------------------------------------------- balances


async def account_balance(conn: AsyncConnection, account: str, party_id: UUID | None = None) -> int:
    """Natural-sign balance: debit-normal accounts debit-credit, credit-normal accounts credit-debit."""
    credit_normal = account in (
        "farmer_payable",
        "party_credit",
        "labour_payable",
        "transport_payable",
        "commission_income",
        "opening_balance_control",
    )
    expr = "credit_paise - debit_paise" if credit_normal else "debit_paise - credit_paise"
    where = "account = :a" + (" AND party_id = :p" if party_id else "")
    row = await fetch_one(
        conn, f"SELECT coalesce(sum({expr}), 0) AS b FROM journal_line WHERE {where}", {"a": account, "p": party_id}
    )
    return int(row["b"]) if row else 0


async def open_debts(conn: AsyncConnection, party_id: UUID, accounts: tuple[str, ...] | None = None) -> list[Debt]:
    rows = await fetch_all(
        conn,
        """
        SELECT * FROM (
          SELECT r.id AS debt_id, r.source_type AS debt_type, r.account, r.effective_date, r.created_at,
                 r.amount_paise,
                 r.amount_paise - coalesce((SELECT sum(a.amount_paise) FROM allocation a
                                            WHERE a.receivable_id = r.id AND {live_a}), 0) AS outstanding,
                 l.short_ref AS lot_ref, s.quantity, s.unit, s.rate_rupees
          FROM receivable r
          JOIN sale s ON s.id = r.sale_id
          JOIN lot l ON l.id = s.lot_id
          WHERE r.party_id = :pid AND {live_r}
          UNION ALL
          SELECT o.id, 'opening', 'buyer_receivable', o.effective_date, o.created_at, o.amount_paise,
                 o.amount_paise - coalesce((SELECT sum(a.amount_paise) FROM allocation a
                                            WHERE a.opening_entry_id = o.id AND {live_a}), 0),
                 NULL, NULL, NULL, NULL
          FROM opening_entry o
          WHERE o.party_id = :pid AND o.kind = 'buyer_receivable' AND {live_o}
        ) d
        ORDER BY effective_date, created_at, debt_id
        """.format(live_a=live("a"), live_r=live("r"), live_o=live("o")),
        {"pid": party_id},
    )
    out = []
    for r in rows:
        if accounts and r["account"] not in accounts:
            continue
        if r["debt_type"] == "opening":
            label = f"Opening balance {r['effective_date'].isoformat()}"
        else:
            kind = {
                "sale": "Sale",
                "sale_fee_farmer": "Farmer fee",
                "sale_fee_buyer": "Buyer fee",
                "commission_true_up": "Commission true-up",
            }[r["debt_type"]]
            label = f"{kind} {r['lot_ref']} {dec_str(r['quantity'])} {r['unit']} x {r['rate_rupees']}"
        out.append(
            Debt(
                debt_id=str(r["debt_id"]),
                debt_type=r["debt_type"],
                account=r["account"],
                effective_date=r["effective_date"],
                created_at=r["created_at"],
                amount_paise=int(r["amount_paise"]),
                outstanding_paise=int(r["outstanding"]),
                label=label,
            )
        )
    return out


def debt_wire(d: Debt) -> dict[str, Any]:
    return {
        "debt_id": d.debt_id,
        "debt_type": d.debt_type,
        "account": d.account,
        "effective_date": d.effective_date.isoformat(),
        "label": d.label,
        "amount_paise": str(d.amount_paise),
        "outstanding_paise": str(d.outstanding_paise),
    }


async def outstanding_advances(conn: AsyncConnection, farmer_id: UUID) -> list[dict[str, Any]]:
    rows = await fetch_all(
        conn,
        """
        SELECT a.id, a.source, a.amount_paise, a.effective_date, a.created_at, a.lot_id,
               a.amount_paise - coalesce((SELECT sum(r.amount_paise) FROM advance_recovery r
                                          WHERE r.advance_id = a.id AND {live_r}), 0) AS outstanding
        FROM advance a WHERE a.farmer_id = :f AND {live_a}
        ORDER BY a.effective_date, a.created_at, a.id
        """.format(live_r=live("r"), live_a=live("a")),
        {"f": farmer_id},
    )
    return [
        {
            "advance_id": str(r["id"]),
            "source": r["source"],
            "effective_date": r["effective_date"].isoformat(),
            "amount_paise": str(r["amount_paise"]),
            "outstanding_paise": str(r["outstanding"]),
        }
        for r in rows
        if int(r["outstanding"]) > 0
    ]


# ---------------------------------------------------------------- party ledger


async def party_ledger(conn: AsyncConnection, party_id: UUID) -> dict[str, Any]:
    rows = await fetch_all(
        conn,
        """
        SELECT jl.account, jl.debit_paise, jl.credit_paise, jl.line_no, j.id AS journal_id, j.memo,
               j.effective_date, j.posting_date, j.posted_at, e.id AS event_id, e.kind AS event_kind,
               r.short_ref AS receipt_ref
        FROM journal_line jl
        JOIN journal j ON j.id = jl.journal_id
        JOIN business_event e ON e.id = j.business_event_id
        LEFT JOIN confirmation_receipt r ON r.business_event_id = e.id
        WHERE jl.party_id = :pid
        ORDER BY j.posting_date, j.posted_at, j.id, jl.line_no
        """,
        {"pid": party_id},
    )
    credit_normal = {"farmer_payable", "party_credit"}
    running: dict[str, int] = {}
    entries = []
    for r in rows:
        acct = r["account"]
        delta = (
            (r["credit_paise"] - r["debit_paise"]) if acct in credit_normal else (r["debit_paise"] - r["credit_paise"])
        )
        running[acct] = running.get(acct, 0) + int(delta)
        entries.append(
            {
                "journal_id": str(r["journal_id"]),
                "business_event_id": str(r["event_id"]),
                "event_kind": r["event_kind"],
                "receipt_ref": r["receipt_ref"],
                "memo": r["memo"],
                "effective_date": r["effective_date"].isoformat(),
                "posting_date": r["posting_date"].isoformat(),
                "posted_at": iso_z(r["posted_at"]),
                "line_no": r["line_no"],
                "entry_id": f"{r['journal_id']}:{r['line_no']}",
                "account": acct,
                "debit_paise": str(r["debit_paise"]),
                "credit_paise": str(r["credit_paise"]),
                "running_balance_paise": str(running[acct]),
            }
        )
    allocations = await fetch_all(
        conn,
        """
        SELECT a.id, a.payment_id, a.receivable_id, a.opening_entry_id, a.amount_paise, p.money_account,
               p.effective_date, rc.short_ref AS receipt_ref,
               EXISTS (SELECT 1 FROM money_reversal mr WHERE mr.original_event_id = a.business_event_id) AS reversed
        FROM allocation a
        JOIN payment p ON p.id = a.payment_id
        LEFT JOIN confirmation_receipt rc ON rc.business_event_id = a.business_event_id
        WHERE p.party_id = :pid
        ORDER BY p.effective_date, a.created_at, a.id
        """,
        {"pid": party_id},
    )
    debts = await open_debts(conn, party_id)
    return {
        "party_id": str(party_id),
        "entries": entries,
        "debts": [debt_wire(d) for d in debts],
        "allocations": [
            {
                "id": str(a["id"]),
                "payment_id": str(a["payment_id"]),
                "debt_id": str(a["receivable_id"] or a["opening_entry_id"]),
                "amount_paise": str(a["amount_paise"]),
                "money_account": a["money_account"],
                "effective_date": a["effective_date"].isoformat(),
                "receipt_ref": a["receipt_ref"],
                "reversed": a["reversed"],
            }
            for a in allocations
        ],
        "advances": await outstanding_advances(conn, party_id),
        "balances": {k: str(v) for k, v in sorted(running.items())},
    }


# ---------------------------------------------------------------- day summary


async def day_summary(conn: AsyncConnection, business_date: date) -> dict[str, Any]:
    """Posted-data day report for the scoped workspace. Drafts are never included."""
    sales = await fetch_all(
        conn,
        """
        SELECT deal_mode, count(*) AS n, coalesce(sum(gross_paise), 0) AS gross,
               coalesce(sum(farmer_fee_paise), 0) AS ff, coalesce(sum(buyer_fee_paise), 0) AS bf
        FROM sale s WHERE effective_date = :d AND {live} GROUP BY deal_mode
        """.format(live=live("s")),
        {"d": business_date},
    )
    by_mode = {r["deal_mode"]: r for r in sales}

    def sale_block(mode: str) -> dict[str, str]:
        r = by_mode.get(mode)
        return {
            "count": str(r["n"] if r else 0),
            "gross_paise": str(r["gross"] if r else 0),
            "farmer_fee_paise": str(r["ff"] if r else 0),
            "buyer_fee_paise": str(r["bf"] if r else 0),
        }

    commission = await fetch_one(
        conn,
        """
        SELECT
          coalesce(sum(jl.credit_paise - jl.debit_paise) FILTER (WHERE j.effective_date = :d), 0) AS c,
          coalesce(sum(jl.credit_paise - jl.debit_paise) FILTER (WHERE j.effective_date < :d), 0) AS prior
        FROM journal_line jl JOIN journal j ON j.id = jl.journal_id
        WHERE jl.account = 'commission_income' AND j.posting_date = :d
        """,
        {"d": business_date},
    )
    money = await fetch_all(
        conn,
        """
        SELECT jl.account, coalesce(sum(jl.debit_paise), 0) AS inflow, coalesce(sum(jl.credit_paise), 0) AS outflow
        FROM journal_line jl JOIN journal j ON j.id = jl.journal_id
        WHERE jl.account IN ('cash', 'upi', 'bank') AND j.posting_date = :d
        GROUP BY jl.account
        """,
        {"d": business_date},
    )
    payments = await fetch_all(
        conn,
        """
        SELECT kind, money_account, coalesce(sum(amount_paise), 0) AS amt, count(*) AS n
        FROM payment p WHERE effective_date = :d AND money_account <> 'party_credit' AND {live}
        GROUP BY kind, money_account
        """.format(live=live("p")),
        {"d": business_date},
    )
    credit_applied = await fetch_one(
        conn,
        "SELECT coalesce(sum(amount_paise), 0) AS a FROM payment p WHERE effective_date = :d "
        f"AND money_account = 'party_credit' AND {live('p')}",
        {"d": business_date},
    )
    pay: dict[str, dict[str, str]] = {}
    for p in payments:
        pay.setdefault(p["kind"], {a: "0" for a in MONEY_ACCOUNTS})[p["money_account"]] = str(p["amt"])
    totals = await fetch_one(
        conn,
        """
        SELECT
          coalesce(sum(debit_paise - credit_paise) FILTER (WHERE account = 'buyer_receivable'), 0) AS br,
          coalesce(sum(debit_paise - credit_paise) FILTER (WHERE account = 'fee_receivable'), 0) AS fr,
          coalesce(sum(credit_paise - debit_paise) FILTER (WHERE account = 'farmer_payable'), 0) AS fp,
          coalesce(sum(debit_paise - credit_paise) FILTER (WHERE account = 'farmer_advance_receivable'), 0) AS fa,
          coalesce(sum(credit_paise - debit_paise) FILTER (WHERE account = 'party_credit'), 0) AS pc,
          coalesce(sum(credit_paise - debit_paise) FILTER (WHERE account = 'labour_payable'), 0) AS lp,
          coalesce(sum(credit_paise - debit_paise) FILTER (WHERE account = 'transport_payable'), 0) AS tp
        FROM journal_line jl JOIN journal j ON j.id = jl.journal_id
        WHERE j.effective_date <= :d
        """,
        {"d": business_date},
    )
    assert totals is not None
    open_lots = await fetch_all(
        conn,
        f"""
        SELECT l.id, l.short_ref, l.crop, l.unit, p.short_ref AS farmer_ref, p.display_name AS farmer_name,
               coalesce({_AVAIL}, 0) AS avail
        FROM lot l JOIN party p ON p.id = l.farmer_id
        LEFT JOIN quantity_movement m ON m.lot_id = l.id
        WHERE l.status = 'open'
        GROUP BY l.id, l.short_ref, l.crop, l.unit, p.short_ref, p.display_name
        HAVING coalesce({_AVAIL}, 0) > 0
        ORDER BY p.short_ref, l.crop, l.short_ref
        """,
    )
    return {
        "business_date": business_date.isoformat(),
        "sales": {"full_settlement": sale_block("full_settlement"), "fee_only": sale_block("fee_only")},
        "fee_only_label": "Fee-only trades: produce value is informational, not broker money.",
        "commission_accrued_paise": str(commission["c"] if commission else 0),
        "prior_period_commission_adjustment_paise": str(commission["prior"] if commission else 0),
        "money_by_account": {
            m["account"]: {"inflow_paise": str(m["inflow"]), "outflow_paise": str(m["outflow"])} for m in money
        },
        "collections_by_mode": pay.get("collection", {a: "0" for a in MONEY_ACCOUNTS}),
        "payouts_by_mode": pay.get("payout", {a: "0" for a in MONEY_ACCOUNTS}),
        "advances_by_mode": pay.get("advance", {a: "0" for a in MONEY_ACCOUNTS}),
        "cost_payments_by_mode": pay.get("cost_payment", {a: "0" for a in MONEY_ACCOUNTS}),
        "party_credit_applied_paise": str(credit_applied["a"] if credit_applied else 0),
        "closing": {
            "buyer_dues_paise": str(totals["br"]),
            "fee_receivable_paise": str(totals["fr"]),
            "farmer_payable_paise": str(totals["fp"]),
            "farmer_advances_paise": str(totals["fa"]),
            "party_credit_paise": str(totals["pc"]),
            "labour_payable_paise": str(totals["lp"]),
            "transport_payable_paise": str(totals["tp"]),
        },
        "open_lots": [
            {
                "lot_id": str(r["id"]),
                "lot_ref": r["short_ref"],
                "farmer_ref": r["farmer_ref"],
                "farmer_name": r["farmer_name"],
                "crop": r["crop"],
                "unit": r["unit"],
                "available_quantity": dec_str(Decimal(r["avail"])),
            }
            for r in open_lots
        ],
        "cash_position_note": "Opening cash is not recorded in this report; cash figures are day movements only.",
    }


async def lot_close_problems(conn: AsyncConnection, ctx: Any, lot: dict[str, Any]) -> list[str]:
    """Lot-close check: every live full-settlement sale on the lot must be in a live settlement."""
    row = await fetch_one(
        conn,
        f"""
        SELECT count(*) AS n FROM sale s
        WHERE s.lot_id = :lot AND s.deal_mode = 'full_settlement' AND {live("s")}
          AND NOT EXISTS (SELECT 1 FROM settlement_item i JOIN settlement st ON st.id = i.settlement_id
                          WHERE i.sale_id = s.id AND {live("st")})
        """,
        {"lot": lot["id"]},
    )
    n = int(row["n"]) if row else 0
    problems = [f"{n} sale(s) on this lot are not settled yet."] if n else []
    for cat, amount in (await uncharged_buyer_charges(conn, lot["id"])).items():
        if amount > 0:
            problems.append(f"Buyer-paid {cat} of {amount} paise on this lot was not charged to any buyer.")
    return problems


async def uncharged_buyer_charges(conn: AsyncConnection, lot_id: UUID) -> dict[str, int]:
    """Buyer-paid lot charges not yet charged to any buyer by live sales."""
    row = await fetch_one(
        conn,
        f"""
        SELECT
          coalesce((SELECT sum(amount_paise) FROM lot_charge c
                    WHERE lot_id = :lot AND payer = 'buyer' AND category = 'labour' AND {live("c")}), 0)
            - coalesce((SELECT sum(buyer_labour_paise) FROM sale s WHERE s.lot_id = :lot AND {live("s")}), 0)
            AS labour,
          coalesce((SELECT sum(amount_paise) FROM lot_charge c
                    WHERE lot_id = :lot AND payer = 'buyer' AND category = 'transport' AND {live("c")}), 0)
            - coalesce((SELECT sum(buyer_transport_paise) FROM sale s WHERE s.lot_id = :lot AND {live("s")}), 0)
            AS transport
        """,
        {"lot": lot_id},
    )
    assert row is not None
    return {"labour": int(row["labour"]), "transport": int(row["transport"])}


async def charge_issues(conn: AsyncConnection, workspace_id: UUID, business_date: date) -> list[dict[str, Any]]:
    """Day-close charge completeness for open lots and lots with activity that day.

    - transport confirmed per lot / flat labour per lot must have been recorded on the lot;
    - buyer-paid charges on a lot with no stock left must have been charged to buyers.
    """
    lots = await fetch_all(
        conn,
        f"""
        SELECT l.id, l.short_ref, l.charge_snapshot,
               coalesce((SELECT {_AVAIL} FROM quantity_movement m WHERE m.lot_id = l.id), 0) AS avail,
               EXISTS (SELECT 1 FROM lot_charge c WHERE c.lot_id = l.id AND c.category = 'transport' AND {live("c")})
                 AS has_transport,
               EXISTS (SELECT 1 FROM lot_charge c WHERE c.lot_id = l.id AND c.category = 'labour' AND {live("c")})
                 AS has_labour
        FROM lot l
        WHERE l.workspace_id = :ws
          AND (l.status = 'open'
               OR EXISTS (SELECT 1 FROM business_event e JOIN quantity_movement m ON m.business_event_id = e.id
                          WHERE m.lot_id = l.id AND e.posting_date = :d))
        ORDER BY l.short_ref
        """,
        {"ws": workspace_id, "d": business_date},
    )
    issues: list[dict[str, Any]] = []
    for lot in lots:
        snap = lot["charge_snapshot"]
        ref = lot["short_ref"]

        def issue(message: str, lot: dict[str, Any] = lot, ref: str = ref) -> None:
            issues.append({"lot_id": str(lot["id"]), "short_ref": ref, "message": message})

        if snap.get("transport", {}).get("basis") == "per_lot_confirmed" and not lot["has_transport"]:
            issue(f"Lot {ref}: transport has not been confirmed (enter the amount, or 0).")
        if snap.get("labour", {}).get("basis") == "flat_per_lot" and not lot["has_labour"]:
            issue(f"Lot {ref}: the lot's labour amount has not been entered.")
        if Decimal(lot["avail"]) <= 0:
            for cat, amount in (await uncharged_buyer_charges(conn, lot["id"])).items():
                if amount > 0:
                    issue(f"Lot {ref}: buyer-paid {cat} of {amount} paise was not charged to any buyer.")
    return issues


async def lot_commission_posted(conn: AsyncConnection, lot_id: UUID) -> dict[str, int]:
    """Live gross and posted commission per side for a lot: sale deltas plus amendment true-ups."""
    row = await fetch_one(
        conn,
        f"""
        SELECT
          coalesce((SELECT sum(gross_paise) FROM sale s WHERE s.lot_id = :lot AND {live("s")}), 0) AS gross,
          coalesce((SELECT sum(farmer_fee_paise) FROM sale s WHERE s.lot_id = :lot AND {live("s")}), 0)
            + coalesce((SELECT sum(amount_paise) FROM commission_adjustment c
                        WHERE c.lot_id = :lot AND c.side = 'farmer' AND {live("c")}), 0) AS farmer,
          coalesce((SELECT sum(buyer_fee_paise) FROM sale s WHERE s.lot_id = :lot AND {live("s")}), 0)
            + coalesce((SELECT sum(amount_paise) FROM commission_adjustment c
                        WHERE c.lot_id = :lot AND c.side = 'buyer' AND {live("c")}), 0) AS buyer
        """,
        {"lot": lot_id},
    )
    assert row is not None
    return {"gross": int(row["gross"]), "farmer": int(row["farmer"]), "buyer": int(row["buyer"])}
