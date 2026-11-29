"""Canonical source snapshots for statements, built only from posted rows (events, journals, sales, settlements,
payments). A snapshot is language independent; its SHA-256 over canonical JSON identifies a document revision."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection

from app.db import fetch_all, fetch_one, scalar
from app.domain.values import dec_str
from app.errors import not_found

SNAPSHOT_VERSION = 1


def canonical_hash(snapshot: dict[str, Any]) -> str:
    raw = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _p(n: Any) -> str:
    return str(int(n or 0))


def _q(d: Any) -> str:
    return dec_str(Decimal(str(d or 0)))


async def reversed_event_ids(conn: AsyncConnection) -> set[UUID]:
    """Business events cancelled by a money reversal (s3-accounting's money_reversal table, when present)."""
    if await scalar(conn, "SELECT to_regclass('money_reversal')") is None:
        return set()
    rows = await fetch_all(conn, "SELECT original_event_id FROM money_reversal")
    return {r["original_event_id"] for r in rows}


def _live(rows: list[dict[str, Any]], reversed_ids: set[UUID]) -> list[dict[str, Any]]:
    return [r for r in rows if r["business_event_id"] not in reversed_ids]


async def _adjustments(conn: AsyncConnection, rev: set[UUID], where: str, params: dict[str, Any]) -> list[dict]:
    """Live commission true-ups (commission_adjustment) after amendments; signed amounts per side."""
    rows = await fetch_all(
        conn,
        f"""
        SELECT c.side, c.amount_paise, c.party_id, c.business_event_id, e.effective_date, l.short_ref AS lot_ref
        FROM commission_adjustment c JOIN business_event e ON e.id = c.business_event_id
        JOIN lot l ON l.id = c.lot_id
        WHERE {where} ORDER BY e.effective_date, c.created_at, c.id
        """,
        params,
    )
    return _live(rows, rev)


def _adj_wire(rows: list[dict]) -> list[dict[str, Any]]:
    return [
        {
            "date": r["effective_date"].isoformat(),
            "lot_ref": r["lot_ref"],
            "side": r["side"],
            "amount_paise": _p(r["amount_paise"]),
        }
        for r in rows
    ]


def _side(rows: list[dict], side: str) -> int:
    return sum(r["amount_paise"] for r in rows if r["side"] == side)


async def _merged(conn: AsyncConnection, party_id: UUID, day: date, own: dict[str, str]) -> dict[str, Any]:
    """Kept party after a merge: each merged-away source's own balances as of the day, listed separately, plus
    the combined total (app.dayclose.merge aggregation rule). Nothing is moved; history stays on each source."""
    from app.dayclose.merge import merged_sources

    sources = []
    total = {k: int(v) for k, v in own.items()}
    for sid in await merged_sources(conn, party_id):
        row = await fetch_one(conn, "SELECT short_ref, display_name FROM party WHERE id = :id", {"id": sid})
        bal = await _balances(conn, sid, day)
        sources.append(
            {
                "party_id": str(sid),
                "ref": row["short_ref"] if row else None,
                "name": row["display_name"] if row else None,
                "closing": bal,
            }
        )
        for k, v in bal.items():
            total[k] = total.get(k, 0) + int(v)
    return {"merged_sources": sources, "combined_closing": {k: _p(v) for k, v in total.items()}}


async def _business(conn: AsyncConnection, workspace_id: UUID) -> dict[str, Any]:
    row = await fetch_one(
        conn,
        "SELECT business_name, mandi_city, shop_ref, configuration, is_sample FROM workspace WHERE id = :ws",
        {"ws": workspace_id},
    )
    if row is None:
        raise not_found("Business")
    return {
        "name": row["business_name"],
        "mandi_city": row["mandi_city"],
        "shop_ref": row["shop_ref"],
        "configuration": row["configuration"],
        "is_sample": row["is_sample"],
    }


async def _party(conn: AsyncConnection, party_id: UUID, role: str) -> dict[str, Any]:
    row = await fetch_one(
        conn,
        """
        SELECT p.id, p.short_ref, p.display_name, p.original_script_name, p.locality
        FROM party p
        WHERE p.id = :id AND EXISTS (SELECT 1 FROM party_role r WHERE r.party_id = p.id AND r.role = :role)
        """,
        {"id": party_id, "role": role},
    )
    if row is None:
        raise not_found("Party")
    return {
        "id": str(row["id"]),
        "ref": row["short_ref"],
        "name": row["display_name"],
        "original_script_name": row["original_script_name"],
        "locality": row["locality"],
    }


async def _balances(conn: AsyncConnection, party_id: UUID, as_of: date, *, before: bool = False) -> dict[str, str]:
    op = "<" if before else "<="
    row = await fetch_one(
        conn,
        f"""
        SELECT
          coalesce(sum(l.debit_paise - l.credit_paise) FILTER (WHERE l.account = 'buyer_receivable'), 0) AS br,
          coalesce(sum(l.credit_paise - l.debit_paise) FILTER (WHERE l.account = 'farmer_payable'), 0) AS fp,
          coalesce(sum(l.debit_paise - l.credit_paise)
                   FILTER (WHERE l.account = 'farmer_advance_receivable'), 0) AS fa,
          coalesce(sum(l.credit_paise - l.debit_paise) FILTER (WHERE l.account = 'party_credit'), 0) AS pc,
          coalesce(sum(l.debit_paise - l.credit_paise) FILTER (WHERE l.account = 'fee_receivable'), 0) AS fr
        FROM journal_line l JOIN journal j ON j.id = l.journal_id
        WHERE l.party_id = :pid AND j.effective_date {op} :d
        """,
        {"pid": party_id, "d": as_of},
    )
    assert row is not None
    return {
        "buyer_receivable_paise": _p(row["br"]),
        "farmer_payable_paise": _p(row["fp"]),
        "farmer_advance_paise": _p(row["fa"]),
        "party_credit_paise": _p(row["pc"]),
        "fee_receivable_paise": _p(row["fr"]),
    }


SALE_COLUMNS = """
    s.id, s.lot_id, s.deal_mode, s.quantity, s.unit, s.rate_rupees, s.gross_paise, s.farmer_fee_paise,
    s.buyer_fee_paise, s.buyer_labour_paise, s.buyer_transport_paise, s.payment_mode, s.effective_date,
    s.business_event_id, s.created_at,
    b.id AS buyer_id, b.short_ref AS buyer_ref, b.display_name AS buyer_name,
    l.short_ref AS lot_ref, l.crop
"""


def _sale_line(s: dict[str, Any]) -> dict[str, Any]:
    return {
        "sale_id": str(s["id"]),
        "date": s["effective_date"].isoformat(),
        "lot_ref": s["lot_ref"],
        "crop": s["crop"],
        "buyer": {"id": str(s["buyer_id"]), "ref": s["buyer_ref"], "name": s["buyer_name"]},
        "deal_mode": s["deal_mode"],
        "quantity": _q(s["quantity"]),
        "unit": s["unit"],
        "rate_rupees": format(Decimal(str(s["rate_rupees"])).quantize(Decimal("0.01")), "f"),
        "gross_paise": _p(s["gross_paise"]),
        "farmer_fee_paise": _p(s["farmer_fee_paise"]),
        "buyer_fee_paise": _p(s["buyer_fee_paise"]),
        "buyer_labour_paise": _p(s["buyer_labour_paise"]),
        "buyer_transport_paise": _p(s["buyer_transport_paise"]),
        "payment_mode": s["payment_mode"],
    }


async def _quantities(
    conn: AsyncConnection, lot_id: UUID, rev: set[UUID]
) -> tuple[dict[str, str], list[UUID], Decimal]:
    """Same rule as domain/lots.py: received = received - amend_out on an arrival (a reversed intake/arrival);
    sold/returned count only non-reversed events (a reversed sale/return puts stock back via amend_in). Remaining
    follows the stock formula; any residual difference is shown as an adjustment."""
    rows = await fetch_all(
        conn,
        "SELECT movement_type, quantity, arrival_id, business_event_id FROM quantity_movement WHERE lot_id = :lot",
        {"lot": lot_id},
    )
    live: dict[str, Decimal] = {}
    stock = Decimal(0)
    received = Decimal(0)
    events: list[UUID] = []
    for r in rows:
        q = Decimal(str(r["quantity"]))
        kind = r["movement_type"]
        stock += q if kind in ("received", "amend_in") else -q
        events.append(r["business_event_id"])
        if kind == "received":
            received += q
        elif kind == "amend_out" and r["arrival_id"] is not None:
            received -= q
        elif not kind.startswith("amend_") and r["business_event_id"] not in rev:
            live[kind] = live.get(kind, Decimal(0)) + q
    sold = live.get("sold", Decimal(0))
    returned = live.get("returned", Decimal(0))
    damaged = live.get("damaged", Decimal(0))
    adjustment = stock - (received - sold - returned - damaged)
    return (
        {
            "received": _q(received),
            "sold": _q(sold),
            "returned": _q(returned),
            "damaged": _q(damaged),
            "adjustment": _q(adjustment),
            "remaining": _q(stock),
        },
        events,
        stock,
    )


async def lot_patti_snapshot(conn: AsyncConnection, workspace_id: UUID, lot_id: UUID) -> tuple[dict, list[UUID]]:
    lot = await fetch_one(
        conn,
        "SELECT id, short_ref, farmer_id, crop, unit, status, business_event_id FROM lot WHERE id = :id",
        {"id": lot_id},
    )
    if lot is None:
        raise not_found("Lot")
    events: list[UUID] = [lot["business_event_id"]]
    rev = await reversed_event_ids(conn)
    quantities, q_events, remaining = await _quantities(conn, lot_id, rev)
    events += q_events

    charges = await fetch_all(
        conn,
        "SELECT category, payer, amount_paise, posted, business_event_id FROM lot_charge WHERE lot_id = :lot",
        {"lot": lot_id},
    )
    charges = _live(charges, rev)
    labour = sum(c["amount_paise"] for c in charges if c["category"] == "labour" and c["payer"] == "farmer")
    transport = sum(c["amount_paise"] for c in charges if c["category"] == "transport" and c["payer"] == "farmer")
    events += [c["business_event_id"] for c in charges]

    sales = await fetch_all(
        conn,
        f"""
        SELECT {SALE_COLUMNS}
        FROM sale s JOIN party b ON b.id = s.buyer_id JOIN lot l ON l.id = s.lot_id
        WHERE s.lot_id = :lot ORDER BY s.effective_date, s.created_at, s.id
        """,
        {"lot": lot_id},
    )
    sales = _live(sales, rev)
    events += [s["business_event_id"] for s in sales]
    full = [s for s in sales if s["deal_mode"] == "full_settlement"]
    fee_only = [s for s in sales if s["deal_mode"] == "fee_only"]
    gross = sum(s["gross_paise"] for s in full)
    farmer_fee = sum(s["farmer_fee_paise"] for s in sales)
    farmer_fee_full = sum(s["farmer_fee_paise"] for s in full)
    adjustments = await _adjustments(conn, rev, "c.lot_id = :lot", {"lot": lot_id})
    events += [a["business_event_id"] for a in adjustments]
    farmer_fee_full += _side(adjustments, "farmer")
    buyer_fee = sum(s["buyer_fee_paise"] for s in sales) + _side(adjustments, "buyer")

    settlements = await fetch_all(
        conn,
        """
        SELECT id, business_date, gross_paise, farmer_fee_paise, labour_paise, transport_paise, proceeds_paise,
               recovery_paise, net_paise, business_event_id
        FROM settlement WHERE lot_id = :lot ORDER BY created_at, id
        """,
        {"lot": lot_id},
    )
    settlements = _live(settlements, rev)
    events += [s["business_event_id"] for s in settlements]
    recoveries = await fetch_all(
        conn,
        """
        SELECT r.amount_paise, r.business_event_id FROM advance_recovery r
        JOIN settlement s ON s.id = r.settlement_id WHERE s.lot_id = :lot
        """,
        {"lot": lot_id},
    )
    recoveries = _live(recoveries, rev)
    events += [r["business_event_id"] for r in recoveries]

    if settlements:
        status = "finalised"
        totals = {
            "gross_paise": sum(s["gross_paise"] for s in settlements),
            "farmer_commission_paise": sum(s["farmer_fee_paise"] for s in settlements),
            "labour_paise": sum(s["labour_paise"] for s in settlements),
            "transport_paise": sum(s["transport_paise"] for s in settlements),
            "advance_recovered_paise": sum(s["recovery_paise"] for s in settlements),
            "net_payable_paise": sum(s["net_paise"] for s in settlements),
        }
    else:
        status = "provisional"
        totals = {
            "gross_paise": gross,
            "farmer_commission_paise": farmer_fee_full,
            "labour_paise": labour,
            "transport_paise": transport,
            "advance_recovered_paise": 0,
            "net_payable_paise": gross - farmer_fee_full - labour - transport,
        }

    # Payouts are recorded against the farmer account, not a lot. Attribute to this lot only payouts made after
    # its settlement, capped at the settled net; earlier payouts stay in the farmer account position below.
    payouts: list[dict[str, Any]] = []
    if settlements:
        payouts = await fetch_all(
            conn,
            """
            SELECT id, money_account, amount_paise, payable_paise, effective_date, business_event_id FROM payment
            WHERE kind = 'payout' AND party_id = :farmer AND payable_paise > 0
              AND created_at >= (SELECT min(created_at) FROM settlement WHERE id = ANY(:sids))
            ORDER BY effective_date, created_at, id
            """,
            {"farmer": lot["farmer_id"], "sids": [st["id"] for st in settlements]},
        )
        payouts = _live(payouts, rev)
    events += [p["business_event_id"] for p in payouts]
    prior = min(sum(p["payable_paise"] for p in payouts), max(0, totals["net_payable_paise"]))
    totals["prior_payouts_paise"] = prior
    totals["remaining_payable_paise"] = totals["net_payable_paise"] - prior
    totals["buyer_fee_paise"] = buyer_fee
    totals["fee_only_gross_paise"] = sum(s["gross_paise"] for s in fee_only)
    totals["fee_only_farmer_fee_paise"] = farmer_fee - sum(s["farmer_fee_paise"] for s in full)
    # Payouts are recorded against the farmer account, not a lot; show the account position separately.
    account = await _balances(conn, lot["farmer_id"], date.max)
    totals["farmer_account_payable_paise"] = int(account["farmer_payable_paise"])
    totals["farmer_account_advance_paise"] = int(account["farmer_advance_paise"])
    totals["farmer_account_fee_due_paise"] = int(account["fee_receivable_paise"])

    is_open = lot["status"] != "closed"
    snapshot = {
        "schema": SNAPSHOT_VERSION,
        "type": "lot_patti",
        "business": await _business(conn, workspace_id),
        "farmer": await _party(conn, lot["farmer_id"], "farmer"),
        "lot": {
            "id": str(lot["id"]),
            "ref": lot["short_ref"],
            "crop": lot["crop"],
            "unit": lot["unit"],
            "status": lot["status"],
            "open": is_open,
            "carried": is_open and remaining > 0,
        },
        "settlement_status": status,
        "quantities": quantities,
        "sales": [_sale_line(s) for s in sales],
        "fee_only": bool(fee_only) and not full,
        "commission_adjustments": _adj_wire(adjustments),
        "payouts": [
            {
                "date": p["effective_date"].isoformat(),
                "mode": p["money_account"],
                "amount_paise": _p(p["payable_paise"]),
            }
            for p in payouts
        ],
        "totals": {k: _p(v) for k, v in totals.items()},
    }
    return snapshot, events


async def farmer_daily_snapshot(
    conn: AsyncConnection, workspace_id: UUID, farmer_id: UUID, day: date
) -> tuple[dict, list[UUID]]:
    farmer = await _party(conn, farmer_id, "farmer")
    events: list[UUID] = []
    rev = await reversed_event_ids(conn)
    sales = await fetch_all(
        conn,
        f"""
        SELECT {SALE_COLUMNS}
        FROM sale s JOIN party b ON b.id = s.buyer_id JOIN lot l ON l.id = s.lot_id
        WHERE s.farmer_id = :farmer AND s.effective_date = :d ORDER BY l.short_ref, s.created_at, s.id
        """,
        {"farmer": farmer_id, "d": day},
    )
    sales = _live(sales, rev)
    events += [s["business_event_id"] for s in sales]
    settlements = await fetch_all(
        conn,
        """
        SELECT s.id, s.lot_id, l.short_ref AS lot_ref, s.gross_paise, s.farmer_fee_paise, s.labour_paise,
               s.transport_paise, s.recovery_paise, s.net_paise, s.business_event_id
        FROM settlement s LEFT JOIN lot l ON l.id = s.lot_id
        WHERE s.farmer_id = :farmer AND s.business_date = :d ORDER BY s.created_at, s.id
        """,
        {"farmer": farmer_id, "d": day},
    )
    settlements = _live(settlements, rev)
    events += [s["business_event_id"] for s in settlements]
    lot_ids = sorted({s["lot_id"] for s in sales} | {s["lot_id"] for s in settlements if s["lot_id"]}, key=str)
    arrivals = await fetch_all(
        conn,
        """
        SELECT DISTINCT m.lot_id FROM quantity_movement m JOIN business_event e ON e.id = m.business_event_id
        JOIN lot l ON l.id = m.lot_id
        WHERE l.farmer_id = :farmer AND m.movement_type = 'received' AND e.effective_date = :d
        """,
        {"farmer": farmer_id, "d": day},
    )
    lot_ids = sorted(set(lot_ids) | {a["lot_id"] for a in arrivals}, key=str)
    lots = []
    for lid in lot_ids:
        lot = await fetch_one(conn, "SELECT id, short_ref, crop, unit, status FROM lot WHERE id = :id", {"id": lid})
        assert lot is not None
        quantities, _, _ = await _quantities(conn, lid, rev)
        day_sales = [s for s in sales if s["lot_id"] == lid]
        lots.append(
            {
                "ref": lot["short_ref"],
                "crop": lot["crop"],
                "unit": lot["unit"],
                "status": lot["status"],
                "open": lot["status"] != "closed",
                "quantities": quantities,
                "sold_today": _q(sum((Decimal(str(s["quantity"])) for s in day_sales), Decimal(0))),
                "gross_today_paise": _p(
                    sum(s["gross_paise"] for s in day_sales if s["deal_mode"] == "full_settlement")
                ),
            }
        )
    lots.sort(key=lambda x: x["ref"])
    payments = await fetch_all(
        conn,
        """
        SELECT kind, money_account, amount_paise, payable_paise, advance_paise, business_event_id FROM payment
        WHERE party_id = :farmer AND kind IN ('payout', 'advance') AND effective_date = :d
        ORDER BY created_at, id
        """,
        {"farmer": farmer_id, "d": day},
    )
    payments = _live(payments, rev)
    events += [p["business_event_id"] for p in payments]
    full = [s for s in sales if s["deal_mode"] == "full_settlement"]
    day_adj = await _adjustments(
        conn, rev, "l.farmer_id = :farmer AND e.effective_date = :d", {"farmer": farmer_id, "d": day}
    )
    events += [a["business_event_id"] for a in day_adj]
    snapshot = {
        "schema": SNAPSHOT_VERSION,
        "type": "farmer_daily_patti",
        "commission_adjustments": _adj_wire(day_adj),
        "business": await _business(conn, workspace_id),
        "farmer": farmer,
        "date": day.isoformat(),
        "has_open_lots": any(lot["open"] for lot in lots),
        "lots": lots,
        "sales": [_sale_line(s) for s in sales],
        "settlements": [
            {
                "lot_ref": s["lot_ref"],
                "gross_paise": _p(s["gross_paise"]),
                "farmer_commission_paise": _p(s["farmer_fee_paise"]),
                "labour_paise": _p(s["labour_paise"]),
                "transport_paise": _p(s["transport_paise"]),
                "advance_recovered_paise": _p(s["recovery_paise"]),
                "net_payable_paise": _p(s["net_paise"]),
            }
            for s in settlements
        ],
        "payouts": [
            {"kind": p["kind"], "mode": p["money_account"], "amount_paise": _p(p["amount_paise"])} for p in payments
        ],
        "totals": {
            "gross_paise": _p(sum(s["gross_paise"] for s in full)),
            "farmer_commission_paise": _p(sum(s["farmer_fee_paise"] for s in full) + _side(day_adj, "farmer")),
            "buyer_fee_paise": _p(sum(s["buyer_fee_paise"] for s in sales) + _side(day_adj, "buyer")),
            "settled_net_paise": _p(sum(s["net_paise"] for s in settlements)),
            "advance_recovered_paise": _p(sum(s["recovery_paise"] for s in settlements)),
            "paid_today_paise": _p(sum(p["amount_paise"] for p in payments)),
        },
        "closing": (closing := await _balances(conn, farmer_id, day)),
        **(await _merged(conn, farmer_id, day, closing)),
    }
    return snapshot, events


async def buyer_statement_snapshot(
    conn: AsyncConnection, workspace_id: UUID, buyer_id: UUID, day: date
) -> tuple[dict, list[UUID]]:
    buyer = await _party(conn, buyer_id, "buyer")
    rev = await reversed_event_ids(conn)
    sales = await fetch_all(
        conn,
        f"""
        SELECT {SALE_COLUMNS}
        FROM sale s JOIN party b ON b.id = s.buyer_id JOIN lot l ON l.id = s.lot_id
        WHERE s.buyer_id = :buyer AND s.effective_date = :d ORDER BY s.created_at, s.id
        """,
        {"buyer": buyer_id, "d": day},
    )
    sales = _live(sales, rev)
    collections = await fetch_all(
        conn,
        """
        SELECT money_account, amount_paise, unapplied_paise, business_event_id FROM payment
        WHERE party_id = :buyer AND kind = 'collection' AND effective_date = :d ORDER BY created_at, id
        """,
        {"buyer": buyer_id, "d": day},
    )
    collections = _live(collections, rev)
    buyer_adj = await _adjustments(
        conn, rev, "c.side = 'buyer' AND c.party_id = :buyer AND e.effective_date = :d", {"buyer": buyer_id, "d": day}
    )
    events = (
        [s["business_event_id"] for s in sales]
        + [c["business_event_id"] for c in collections]
        + [a["business_event_id"] for a in buyer_adj]
    )
    snapshot = {
        "schema": SNAPSHOT_VERSION,
        "type": "buyer_statement",
        "commission_adjustments": _adj_wire(buyer_adj),
        "business": await _business(conn, workspace_id),
        "buyer": buyer,
        "date": day.isoformat(),
        "opening": await _balances(conn, buyer_id, day, before=True),
        "sales": [_sale_line(s) for s in sales],
        "collections": [
            {
                "mode": c["money_account"],
                "amount_paise": _p(c["amount_paise"]),
                "unapplied_paise": _p(c["unapplied_paise"]),
            }
            for c in collections
        ],
        "totals": {
            "gross_paise": _p(sum(s["gross_paise"] for s in sales if s["deal_mode"] == "full_settlement")),
            "buyer_fee_paise": _p(sum(s["buyer_fee_paise"] for s in sales) + _side(buyer_adj, "buyer")),
            "buyer_labour_paise": _p(sum(s["buyer_labour_paise"] for s in sales)),
            "buyer_transport_paise": _p(sum(s["buyer_transport_paise"] for s in sales)),
            "collected_paise": _p(sum(c["amount_paise"] for c in collections)),
        },
        "closing": (closing := await _balances(conn, buyer_id, day)),
        **(await _merged(conn, buyer_id, day, closing)),
    }
    return snapshot, events
