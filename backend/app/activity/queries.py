"""Scoped read model for the day activity feed. Posted rows only; drafts never appear.

Every query runs inside the caller's workspace transaction (RLS scope) and also filters the business event by the
scoped workspace id. Day totals come from the day-summary report so the two never disagree.
"""

from __future__ import annotations

import base64
import binascii
import json
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection

from app.db import fetch_all, fetch_one
from app.domain.values import dec_str, iso_z, rate_str

KINDS = ("arrival", "sale", "money", "lot", "correction", "day")
MAX_LIMIT = 200
DEFAULT_LIMIT = 50

_EVENT_COLS = """
    e.id AS event_id, e.kind AS event_kind, e.posted_at, e.effective_date AS event_effective_date,
    e.posting_date, e.draft_id, cr.id AS receipt_id, cr.short_ref AS receipt_ref,
    EXISTS (SELECT 1 FROM money_reversal mr WHERE mr.original_event_id = e.id) AS reversed
"""


def _event_join(alias: str) -> str:
    return f"""
    JOIN business_event e ON e.id = {alias}.business_event_id AND e.workspace_id = :ws
    LEFT JOIN LATERAL (
        SELECT c.id, c.short_ref FROM confirmation_receipt c WHERE c.business_event_id = e.id
        ORDER BY c.created_at LIMIT 1
    ) cr ON true
    """


class CursorError(ValueError):
    pass


SortKey = tuple[datetime, str, int, str]

# Which records an amendment's original event touched, for lot/party filters on corrections.
_TOUCHED = """
EXISTS (SELECT 1 FROM (
    SELECT s.business_event_id AS ev, s.lot_id, s.farmer_id AS party_id FROM sale s
    UNION ALL SELECT s.business_event_id, s.lot_id, s.buyer_id FROM sale s
    UNION ALL SELECT a.business_event_id, a.lot_id, l.farmer_id FROM arrival a JOIN lot l ON l.id = a.lot_id
    UNION ALL SELECT y.business_event_id, y.lot_id, y.party_id FROM payment y
    UNION ALL SELECT t.business_event_id, t.lot_id, t.farmer_id FROM settlement t
    UNION ALL SELECT r.business_event_id, r.lot_id, l.farmer_id FROM stock_return r JOIN lot l ON l.id = r.lot_id
    UNION ALL SELECT o.business_event_id, NULL::uuid, o.party_id FROM opening_entry o
) t WHERE t.ev = x.original_event_id AND {cond})
"""


@dataclass(frozen=True)
class Scope:
    """What to list: one business day and/or one lot and/or one party, after an optional keyset cursor."""

    ws: UUID
    day: date | None = None
    lot_id: UUID | None = None
    party_id: UUID | None = None
    cursor: SortKey | None = None
    limit: int = DEFAULT_LIMIT


def _where(
    s: Scope,
    alias: str,
    *,
    seq: int = 1,
    date_col: str,
    lot_sql: str | None,
    party_sql: str | None,
    extra: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """WHERE + ORDER + LIMIT for one loader. Each loader has a constant `seq`, so the cursor comparison is the
    loader's full sort key and every loader returns at most limit+1 rows after the cursor (true keyset paging).
    `lot_sql`/`party_sql` of None means the record type cannot belong to a lot/party: no rows under that filter."""
    clauses: list[str] = [extra] if extra else []
    params: dict[str, Any] = {"ws": s.ws, "lim": s.limit + 1}
    if s.day is not None:
        clauses.append(f"{date_col} = :d")
        params["d"] = s.day
    if s.lot_id is not None:
        clauses.append(lot_sql or "false")
        params["lot"] = s.lot_id
    if s.party_id is not None:
        clauses.append(party_sql or "false")
        params["party"] = s.party_id
    if s.cursor is not None:
        clauses.append(
            f"(e.posted_at, e.id, {seq}, {alias}.id) < (:c_at, CAST(:c_ev AS uuid), :c_seq, CAST(:c_id AS uuid))"
        )
        params.update(c_at=s.cursor[0], c_ev=s.cursor[1], c_seq=s.cursor[2], c_id=s.cursor[3])
    where = " AND ".join(clauses) or "true"
    return f"WHERE {where} ORDER BY e.posted_at DESC, e.id DESC, {alias}.id DESC LIMIT :lim", params


def encode_cursor(key: SortKey) -> str:
    raw = json.dumps([key[0].isoformat(), key[1], key[2], key[3]], separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(value: str) -> SortKey:
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        posted, event_id, seq, item_id = json.loads(raw)
        at = datetime.fromisoformat(posted)
        if at.tzinfo is None or not isinstance(seq, int):
            raise CursorError("cursor")
        return (at, str(UUID(event_id)), seq, str(UUID(item_id)))
    except (binascii.Error, ValueError, TypeError, json.JSONDecodeError) as exc:
        raise CursorError("cursor") from exc


@dataclass
class _Item:
    key: SortKey
    body: dict[str, Any]
    party_ids: list[tuple[UUID, str]]
    lot_id: UUID | None


_DIRECTION = {"collection": "in", "payout": "out", "advance": "out", "cost_payment": "out"}


def _p(v: Any) -> str | None:
    return None if v is None else str(int(v))


def _q(v: Any) -> str | None:
    return None if v is None else dec_str(Decimal(str(v)))


def _item(
    row: dict[str, Any],
    *,
    kind: str,
    subtype: str,
    record_id: UUID,
    business_date: date,
    seq: int = 1,
    parties: list[tuple[UUID | None, str]] | None = None,
    lot_id: UUID | None = None,
    quantity: Any = None,
    unit: str | None = None,
    rate: Any = None,
    amount_paise: Any = None,
    payment_mode: str | None = None,
    detail: dict[str, Any] | None = None,
) -> _Item:
    body = {
        "kind": kind,
        "subtype": subtype,
        "id": str(record_id),
        "event_id": str(row["event_id"]),
        "short_ref": row["receipt_ref"],
        "occurred_at": iso_z(row["posted_at"]),
        "business_date": business_date.isoformat(),
        "posting_date": row["posting_date"].isoformat(),
        "parties": [],
        "lot": None,
        "quantity": _q(quantity),
        "unit": unit,
        "rate": rate_str(Decimal(str(rate))) if rate is not None else None,
        "amount_paise": _p(amount_paise),
        "payment_mode": payment_mode,
        "direction": _DIRECTION.get(subtype) if kind == "money" else None,
        "receipt_id": str(row["receipt_id"]) if row["receipt_id"] else None,
        "draft_id": str(row["draft_id"]) if row["draft_id"] else None,
        "source": None,
        "source_message_id": None,
        "source_channel": None,
        "reversed": bool(row["reversed"]),
        "detail": detail or {},
    }
    return _Item(
        key=(row["posted_at"], str(row["event_id"]), seq, str(record_id)),
        body=body,
        party_ids=[(pid, role) for pid, role in (parties or []) if pid is not None],
        lot_id=lot_id,
    )


async def _arrivals(conn: AsyncConnection, s: Scope) -> list[_Item]:
    w, p = _where(s, "a", date_col="e.effective_date", lot_sql="a.lot_id = :lot", party_sql="l.farmer_id = :party")
    rows = await fetch_all(
        conn,
        f"""
        SELECT a.id, a.lot_id, a.quantity, a.unit, l.farmer_id, {_EVENT_COLS}
        FROM arrival a JOIN lot l ON l.id = a.lot_id {_event_join("a")}
        {w}
        """,
        p,
    )
    return [
        _item(
            r,
            kind="arrival",
            subtype="lot_intake" if r["event_kind"] == "lot_intake" else "lot_arrival",
            record_id=r["id"],
            business_date=r["event_effective_date"],
            parties=[(r["farmer_id"], "farmer")],
            lot_id=r["lot_id"],
            quantity=r["quantity"],
            unit=r["unit"],
        )
        for r in rows
    ]


async def _intake_advances(conn: AsyncConnection, s: Scope) -> list[_Item]:
    """New cash handed over with a lot intake: an advance row with no payment row of its own."""
    w, p = _where(
        s,
        "v",
        seq=0,
        date_col="v.effective_date",
        lot_sql="v.lot_id = :lot",
        party_sql="v.farmer_id = :party",
        extra="v.source = 'new_cash' AND e.kind = 'lot_intake'",
    )
    rows = await fetch_all(
        conn,
        f"""
        SELECT v.id, v.farmer_id, v.lot_id, v.amount_paise, v.money_account, v.effective_date, {_EVENT_COLS}
        FROM advance v {_event_join("v")}
        {w}
        """,
        p,
    )
    return [
        _item(
            r,
            kind="money",
            subtype="advance",
            record_id=r["id"],
            business_date=r["effective_date"],
            seq=0,
            parties=[(r["farmer_id"], "farmer")],
            lot_id=r["lot_id"],
            amount_paise=r["amount_paise"],
            payment_mode=r["money_account"],
            detail={"source": "lot_intake"},
        )
        for r in rows
    ]


async def _sales(conn: AsyncConnection, s: Scope) -> list[_Item]:
    w, p = _where(
        s,
        "s",
        date_col="s.effective_date",
        lot_sql="s.lot_id = :lot",
        party_sql="(s.farmer_id = :party OR s.buyer_id = :party)",
    )
    rows = await fetch_all(
        conn,
        f"""
        SELECT s.id, s.lot_id, s.farmer_id, s.buyer_id, s.deal_mode, s.quantity, s.unit, s.rate_rupees,
               s.gross_paise, s.farmer_fee_paise, s.buyer_fee_paise, s.buyer_labour_paise, s.buyer_transport_paise,
               s.payment_mode, s.amount_received_paise, s.effective_date, s.source_message_id, {_EVENT_COLS}
        FROM sale s {_event_join("s")}
        {w}
        """,
        p,
    )
    out = []
    for r in rows:
        it = _item(
            r,
            kind="sale",
            subtype=r["deal_mode"],
            record_id=r["id"],
            business_date=r["effective_date"],
            seq=1,
            parties=[(r["farmer_id"], "farmer"), (r["buyer_id"], "buyer")],
            lot_id=r["lot_id"],
            quantity=r["quantity"],
            unit=r["unit"],
            rate=r["rate_rupees"],
            amount_paise=r["gross_paise"],
            payment_mode=r["payment_mode"],
            detail={
                "deal_mode": r["deal_mode"],
                "farmer_fee_paise": _p(r["farmer_fee_paise"]),
                "buyer_fee_paise": _p(r["buyer_fee_paise"]),
                "buyer_labour_paise": _p(r["buyer_labour_paise"]),
                "buyer_transport_paise": _p(r["buyer_transport_paise"]),
                "amount_received_paise": _p(r["amount_received_paise"]),
            },
        )
        if r["source_message_id"]:
            it.body["source_message_id"] = str(r["source_message_id"])
        out.append(it)
    return out


async def _payments(conn: AsyncConnection, s: Scope) -> list[_Item]:
    w, p = _where(
        s, "y", seq=0, date_col="y.effective_date", lot_sql="y.lot_id = :lot", party_sql="y.party_id = :party"
    )
    rows = await fetch_all(
        conn,
        f"""
        SELECT y.id, y.kind, y.party_id, y.category, y.money_account, y.amount_paise, y.payable_paise,
               y.advance_paise, y.unapplied_paise, y.sale_id, y.lot_id, y.note, y.effective_date,
               pr.role AS party_role, {_EVENT_COLS}
        FROM payment y {_event_join("y")}
        LEFT JOIN LATERAL (
            SELECT r.role FROM party_role r WHERE r.party_id = y.party_id ORDER BY r.role DESC LIMIT 1
        ) pr ON true
        {w}
        """,
        p,
    )
    out = []
    for r in rows:
        kind = r["kind"]
        role = "buyer" if kind == "collection" else "farmer" if kind in ("payout", "advance") else r["party_role"]
        detail: dict[str, Any] = {}
        if kind == "collection":
            detail["unapplied_paise"] = _p(r["unapplied_paise"])
            detail["sale_id"] = str(r["sale_id"]) if r["sale_id"] else None
        elif kind == "payout":
            detail["from_payable_paise"] = _p(r["payable_paise"])
            detail["excess_advance_paise"] = _p(r["advance_paise"])
        elif kind == "cost_payment":
            detail["category"] = r["category"]
        if r["note"]:
            detail["note"] = r["note"]
        out.append(
            _item(
                r,
                kind="money",
                subtype=kind,
                record_id=r["id"],
                business_date=r["effective_date"],
                seq=0,
                parties=[(r["party_id"], role or "buyer")],
                lot_id=r["lot_id"],
                amount_paise=r["amount_paise"],
                payment_mode=r["money_account"],
                detail=detail,
            )
        )
    return out


async def _settlements(conn: AsyncConnection, s: Scope) -> list[_Item]:
    w, p = _where(s, "t", date_col="e.effective_date", lot_sql="t.lot_id = :lot", party_sql="t.farmer_id = :party")
    rows = await fetch_all(
        conn,
        f"""
        SELECT t.id, t.subject_type, t.lot_id, t.farmer_id, t.gross_paise, t.farmer_fee_paise, t.labour_paise,
               t.transport_paise, t.proceeds_paise, t.recovery_paise, t.net_paise, {_EVENT_COLS}
        FROM settlement t {_event_join("t")}
        {w}
        """,
        p,
    )
    return [
        _item(
            r,
            kind="money",
            subtype="settlement",
            record_id=r["id"],
            business_date=r["event_effective_date"],
            parties=[(r["farmer_id"], "farmer")],
            lot_id=r["lot_id"],
            amount_paise=r["net_paise"],
            detail={
                "subject": r["subject_type"],
                "gross_paise": _p(r["gross_paise"]),
                "farmer_fee_paise": _p(r["farmer_fee_paise"]),
                "labour_paise": _p(r["labour_paise"]),
                "transport_paise": _p(r["transport_paise"]),
                "proceeds_paise": _p(r["proceeds_paise"]),
                "recovery_paise": _p(r["recovery_paise"]),
                "net_paise": _p(r["net_paise"]),
            },
        )
        for r in rows
    ]


async def _lot_events(conn: AsyncConnection, s: Scope) -> list[_Item]:
    w, p = _where(s, "x", date_col="e.effective_date", lot_sql="x.lot_id = :lot", party_sql="l.farmer_id = :party")
    returns = await fetch_all(
        conn,
        f"""
        SELECT x.id, x.lot_id, x.quantity, x.reason, l.unit, l.farmer_id, {_EVENT_COLS}
        FROM stock_return x JOIN lot l ON l.id = x.lot_id {_event_join("x")}
        {w}
        """,
        p,
    )
    carries = await fetch_all(
        conn,
        f"""
        SELECT x.id, x.lot_id, x.quantity, x.from_date, x.to_date, l.unit, l.farmer_id, {_EVENT_COLS}
        FROM lot_carry x JOIN lot l ON l.id = x.lot_id {_event_join("x")}
        {w}
        """,
        p,
    )
    closes = await fetch_all(
        conn,
        f"""
        SELECT x.id, x.lot_id, x.disposition, l.unit, l.farmer_id, {_EVENT_COLS}
        FROM lot_closure x JOIN lot l ON l.id = x.lot_id {_event_join("x")}
        {w}
        """,
        p,
    )
    out = [
        _item(
            r,
            kind="lot",
            subtype="lot_return",
            record_id=r["id"],
            business_date=r["event_effective_date"],
            parties=[(r["farmer_id"], "farmer")],
            lot_id=r["lot_id"],
            quantity=r["quantity"],
            unit=r["unit"],
            detail={"reason": r["reason"]},
        )
        for r in returns
    ]
    out += [
        _item(
            r,
            kind="lot",
            subtype="lot_carry",
            record_id=r["id"],
            business_date=r["event_effective_date"],
            parties=[(r["farmer_id"], "farmer")],
            lot_id=r["lot_id"],
            quantity=r["quantity"],
            unit=r["unit"],
            detail={"from_date": r["from_date"].isoformat(), "to_date": r["to_date"].isoformat()},
        )
        for r in carries
    ]
    out += [
        _item(
            r,
            kind="lot",
            subtype="lot_close",
            record_id=r["id"],
            business_date=r["event_effective_date"],
            parties=[(r["farmer_id"], "farmer")],
            lot_id=r["lot_id"],
            unit=r["unit"],
            detail={"disposition": r["disposition"]},
        )
        for r in closes
    ]
    return out


async def _corrections(conn: AsyncConnection, s: Scope) -> list[_Item]:
    """Corrections appear on the day they were posted; each label keeps the original effective date."""
    w, p = _where(
        s,
        "x",
        date_col="e.posting_date",
        lot_sql=_TOUCHED.format(cond="t.lot_id = :lot"),
        party_sql=_TOUCHED.format(cond="t.party_id = :party"),
    )
    amendments = await fetch_all(
        conn,
        f"""
        SELECT x.id, x.action, x.reason, x.original_event_id, x.original_effective_date, x.prior_period,
               o.kind AS original_kind, {_EVENT_COLS}
        FROM amendment_link x JOIN business_event o ON o.id = x.original_event_id
        JOIN business_event e ON e.id = x.amendment_event_id AND e.workspace_id = :ws
        LEFT JOIN LATERAL (
            SELECT c.id, c.short_ref FROM confirmation_receipt c WHERE c.business_event_id = e.id
            ORDER BY c.created_at LIMIT 1
        ) cr ON true
        {w}
        """,
        p,
    )
    w, p = _where(
        s,
        "x",
        date_col="e.posting_date",
        lot_sql=None,
        party_sql="(x.source_party_id = :party OR x.target_party_id = :party)",
    )
    merges = await fetch_all(
        conn,
        f"""
        SELECT x.id, x.source_party_id, x.target_party_id, x.mapping_version, {_EVENT_COLS}
        FROM party_merge x {_event_join("x")}
        {w}
        """,
        p,
    )
    out = [
        _item(
            r,
            kind="correction",
            subtype="amendment",
            record_id=r["id"],
            business_date=r["event_effective_date"],
            detail={
                "action": r["action"],
                "reason": r["reason"],
                "original_kind": r["original_kind"],
                "original_event_id": str(r["original_event_id"]),
                "original_effective_date": r["original_effective_date"].isoformat(),
                "prior_period": bool(r["prior_period"]),
            },
        )
        for r in amendments
    ]
    out += [
        _item(
            r,
            kind="correction",
            subtype="party_merge",
            record_id=r["id"],
            business_date=r["event_effective_date"],
            detail={
                "source_party_id": str(r["source_party_id"]),
                "target_party_id": str(r["target_party_id"]),
                "mapping_version": r["mapping_version"],
            },
        )
        for r in merges
    ]
    return out


async def _day_close(conn: AsyncConnection, s: Scope) -> list[_Item]:
    w, p = _where(s, "x", date_col="x.local_date", lot_sql=None, party_sql=None)
    rows = await fetch_all(
        conn,
        f"""
        SELECT x.id, x.local_date, x.snapshot_hash, x.exceptions, {_EVENT_COLS}
        FROM day_close_snapshot x {_event_join("x")}
        {w}
        """,
        p,
    )
    return [
        _item(
            r,
            kind="day",
            subtype="day_close",
            record_id=r["id"],
            business_date=r["local_date"],
            detail={"snapshot_hash": r["snapshot_hash"], "exceptions": len(r["exceptions"] or [])},
        )
        for r in rows
    ]


_LOADERS = {
    "arrival": (_arrivals,),
    "sale": (_sales,),
    "money": (_payments, _intake_advances, _settlements),
    "lot": (_lot_events,),
    "correction": (_corrections,),
    "day": (_day_close,),
}


async def _hydrate(conn: AsyncConnection, items: list[_Item]) -> None:
    party_ids = list({pid for it in items for pid, _ in it.party_ids})
    lot_ids = list({it.lot_id for it in items if it.lot_id is not None})
    parties = {
        r["id"]: r
        for r in (
            await fetch_all(
                conn, "SELECT id, short_ref, display_name FROM party WHERE id = ANY(:ids)", {"ids": party_ids}
            )
            if party_ids
            else []
        )
    }
    lots = {
        r["id"]: r
        for r in (
            await fetch_all(
                conn,
                """
                SELECT l.id, l.short_ref, l.crop, l.unit,
                  coalesce(sum(CASE WHEN m.movement_type = 'received' THEN m.quantity
                                    WHEN m.movement_type = 'amend_out' AND m.arrival_id IS NOT NULL THEN -m.quantity
                               END), 0) AS received
                FROM lot l LEFT JOIN quantity_movement m ON m.lot_id = l.id
                WHERE l.id = ANY(:ids) GROUP BY l.id
                """,
                {"ids": lot_ids},
            )
            if lot_ids
            else []
        )
    }
    draft_ids = list({UUID(it.body["draft_id"]) for it in items if it.body["draft_id"]})
    message_ids = list({UUID(it.body["source_message_id"]) for it in items if it.body["source_message_id"]})
    by_draft: dict[str, dict[str, Any]] = {}
    by_id: dict[str, dict[str, Any]] = {}
    if draft_ids or message_ids:
        msgs = await fetch_all(
            conn,
            """
            SELECT id, kind, channel, draft_ids, reply_to_draft_id, received_at FROM source_message
            WHERE draft_ids && CAST(:dids AS uuid[])
               OR reply_to_draft_id = ANY(CAST(:dids AS uuid[]))
               OR id = ANY(CAST(:mids AS uuid[]))
            ORDER BY received_at, id
            """,
            {"dids": draft_ids, "mids": message_ids},
        )
        for m in msgs:
            by_id[str(m["id"])] = m
            for did in [*(m["draft_ids"] or []), m["reply_to_draft_id"]]:
                if did is not None:
                    by_draft.setdefault(str(did), m)
    for it in items:
        b = it.body
        b["parties"] = [
            {
                "id": str(pid),
                "short_ref": parties[pid]["short_ref"],
                "name": parties[pid]["display_name"],
                "role": role,
            }
            for pid, role in it.party_ids
            if pid in parties
        ]
        if it.lot_id is not None and it.lot_id in lots:
            lot = lots[it.lot_id]
            b["lot"] = {
                "id": str(lot["id"]),
                "short_ref": lot["short_ref"],
                "crop": lot["crop"],
                "quantity": _q(lot["received"]),
                "unit": lot["unit"],
            }
        msg = by_id.get(b["source_message_id"] or "") or by_draft.get(b["draft_id"] or "")
        if msg is not None:
            b["source"] = "voice" if msg["kind"] == "audio" else "text"
            b["source_message_id"] = str(msg["id"])
            b["source_channel"] = msg["channel"]
        elif b["draft_id"] is None:
            b["source"] = "system"


async def _totals(conn: AsyncConnection, ws: UUID, d: date) -> dict[str, Any]:
    from app.documents.reports import day_summary

    s = await day_summary(conn, d)
    arrivals = await fetch_all(
        conn,
        """
        SELECT a.unit, count(*) AS n, sum(a.quantity) AS q
        FROM arrival a JOIN business_event e ON e.id = a.business_event_id AND e.workspace_id = :ws
        WHERE e.effective_date = :d
          AND NOT EXISTS (SELECT 1 FROM money_reversal mr WHERE mr.original_event_id = e.id)
        GROUP BY a.unit ORDER BY a.unit
        """,
        {"ws": ws, "d": d},
    )
    intake_adv = await fetch_all(
        conn,
        """
        SELECT coalesce(sum(v.amount_paise), 0) AS a
        FROM advance v JOIN business_event e ON e.id = v.business_event_id AND e.workspace_id = :ws
        WHERE v.effective_date = :d AND v.source = 'new_cash' AND e.kind = 'lot_intake'
          AND NOT EXISTS (SELECT 1 FROM money_reversal mr WHERE mr.original_event_id = e.id)
        """,
        {"ws": ws, "d": d},
    )

    def total(block: dict[str, str]) -> str:
        return str(sum(int(v) for v in block.values()))

    full, fee_only = s["sales"]["full_settlement"], s["sales"]["fee_only"]
    return {
        "arrivals_count": sum(int(r["n"]) for r in arrivals),
        "arrival_quantity_by_unit": {r["unit"]: _q(r["q"]) for r in arrivals},
        "sales_count": int(full["count"]) + int(fee_only["count"]),
        "sales_value_paise": str(int(full["gross_paise"]) + int(fee_only["gross_paise"])),
        "fee_only_value_paise": fee_only["gross_paise"],
        "collected_paise": total(s["collections_by_mode"]),
        "paid_out_paise": total(s["payouts_by_mode"]),
        "advances_paise": total(s["advances_by_mode"]),
        "intake_advances_paise": str(int(intake_adv[0]["a"])),
        "costs_paise": total(s["cost_payments_by_mode"]),
        "commission_paise": s["commission_accrued_paise"],
        "party_credit_applied_paise": s["party_credit_applied_paise"],
    }


async def _day_status(conn: AsyncConnection, ws: UUID, d: date) -> str | None:
    row = await fetch_one(
        conn, "SELECT status FROM business_day WHERE workspace_id = :ws AND local_date = :d", {"ws": ws, "d": d}
    )
    return row["status"] if row else None


async def activity_feed(conn: AsyncConnection, s: Scope, *, kind: str | None = None) -> dict[str, Any]:
    """One page of confirmed records, newest first. Day totals only for an unfiltered day view."""
    kinds = (kind,) if kind else KINDS
    items: list[_Item] = []
    for k in kinds:
        for loader in _LOADERS[k]:
            items.extend(await loader(conn, s))
    items.sort(key=lambda it: it.key, reverse=True)
    if s.cursor is not None:
        items = [it for it in items if it.key < s.cursor]
    page = items[: s.limit]
    await _hydrate(conn, page)
    day_view = s.day is not None and s.lot_id is None and s.party_id is None
    return {
        "workspace_id": str(s.ws),
        "date": s.day.isoformat() if s.day else None,
        "lot_id": str(s.lot_id) if s.lot_id else None,
        "party_id": str(s.party_id) if s.party_id else None,
        "day_status": await _day_status(conn, s.ws, s.day) if s.day else None,
        "kind": kind,
        "items": [it.body for it in page],
        "next_cursor": encode_cursor(page[-1].key) if len(items) > s.limit else None,
        "totals": await _totals(conn, s.ws, s.day) if day_view and s.day else None,
    }
