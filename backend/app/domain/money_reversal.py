"""Reversal hook for amendments: undo a posted money event without touching its immutable rows.

The caller (amendment confirmation) owns the reversal business_event and posts the returned lines as its journal.
"""

from __future__ import annotations

import uuid
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection

from app.context import WorkspaceContext
from app.db import execute, fetch_all, fetch_one
from app.domain.accounting import account_balance, live, lock_lots, lock_parties
from app.domain.ledger import Line
from app.domain.lots import lot_stock
from app.errors import conflict, validation

REVERSIBLE_KINDS = (
    "sale",
    "collection",
    "payout",
    "advance",
    "cost_payment",
    "settlement",
    "lot_return",
    "lot_arrival",
    "lot_intake",
)


async def _blocked(problems: list[str]) -> None:
    if problems:
        raise conflict(
            "reversal_blocked", "This entry has later dependent entries; reverse those first.", {"problems": problems}
        )


async def reverse_money_event(
    conn: AsyncConnection, ctx: WorkspaceContext, original_event_id: UUID, reversal_event_id: UUID
) -> list[Line]:
    """Validate, record the reversal and stock undo, and return mirrored journal lines (not posted)."""
    event = await fetch_one(conn, "SELECT id, kind FROM business_event WHERE id = :id", {"id": original_event_id})
    if event is None or event["kind"] not in REVERSIBLE_KINDS:
        raise validation({"original_event_id": "Choose a saved sale, payment, settlement or return."})
    kind = event["kind"]
    ev = {"ev": original_event_id}

    sale = await fetch_one(conn, "SELECT * FROM sale WHERE business_event_id = :ev", ev)
    ret = await fetch_one(conn, "SELECT * FROM stock_return WHERE business_event_id = :ev", ev)
    settlement = await fetch_one(conn, "SELECT * FROM settlement WHERE business_event_id = :ev", ev)
    payment = await fetch_one(conn, "SELECT * FROM payment WHERE business_event_id = :ev AND sale_id IS NULL", ev)
    arrivals = await fetch_all(conn, "SELECT * FROM arrival WHERE business_event_id = :ev", ev)
    lot_ids = [r["lot_id"] for r in (sale, ret, *arrivals) if r]
    if settlement:
        lot_ids += [
            r["lot_id"]
            for r in await fetch_all(
                conn,
                "SELECT DISTINCT s.lot_id FROM settlement_item i JOIN sale s ON s.id = i.sale_id "
                "WHERE i.settlement_id = :sid",
                {"sid": settlement["id"]},
            )
        ]
    party_ids = [
        r["party_id"]
        for r in await fetch_all(
            conn,
            "SELECT DISTINCT jl.party_id FROM journal_line jl JOIN journal j ON j.id = jl.journal_id "
            "WHERE j.business_event_id = :ev AND jl.party_id IS NOT NULL",
            ev,
        )
    ]
    for r in (sale, settlement, payment):
        if r:
            party_ids += [r[k] for k in ("farmer_id", "buyer_id", "party_id") if r.get(k)]
    await lock_lots(conn, lot_ids)
    await lock_parties(conn, party_ids)

    if await fetch_one(conn, "SELECT 1 AS x FROM money_reversal WHERE original_event_id = :ev", ev):
        raise conflict("already_reversed", "This entry was already reversed.")

    problems: list[str] = []
    if sale:
        settled = await fetch_one(
            conn,
            f"""
            SELECT 1 AS x FROM settlement_item i JOIN settlement st ON st.id = i.settlement_id
            WHERE i.sale_id = :sid AND {live("st")}
            """,
            {"sid": sale["id"]},
        )
        if settled:
            problems.append("The sale is included in a settlement; reverse the settlement first.")
        foreign = await fetch_one(
            conn,
            f"""
            SELECT coalesce(sum(a.amount_paise), 0) AS n FROM allocation a JOIN receivable r ON r.id = a.receivable_id
            WHERE r.sale_id = :sid AND a.business_event_id <> :ev AND {live("a")}
            """,
            {"sid": sale["id"], "ev": original_event_id},
        )
        if foreign and int(foreign["n"]):
            problems.append("Collections were applied to this sale; reverse those collections first.")
        lot = await fetch_one(conn, "SELECT status FROM lot WHERE id = :id", {"id": sale["lot_id"]})
        if lot and lot["status"] == "closed":
            problems.append("The lot is closed.")
    if payment or arrivals:
        recovered = await fetch_one(
            conn,
            f"""
            SELECT 1 AS x FROM advance_recovery r JOIN advance a ON a.id = r.advance_id
            WHERE a.business_event_id = :ev AND {live("r")}
            """,
            ev,
        )
        if recovered:
            problems.append("The advance recorded by this entry was already recovered in a settlement.")
    for arrival in arrivals:
        _, available = await lot_stock(conn, arrival["lot_id"])
        if available < arrival["quantity"]:
            problems.append("Part of this delivery was already sold or returned; reverse those entries first.")
        lot = await fetch_one(conn, "SELECT status FROM lot WHERE id = :id", {"id": arrival["lot_id"]})
        if lot and lot["status"] == "closed":
            problems.append("The lot is closed.")
    if arrivals:
        settled = await fetch_one(
            conn,
            f"""
            SELECT 1 AS x FROM settlement_item i JOIN settlement st ON st.id = i.settlement_id
            JOIN lot_charge c ON c.id = i.lot_charge_id
            WHERE c.business_event_id = :ev AND {live("st")}
            """,
            ev,
        )
        if settled:
            problems.append("This delivery's charges are in a settlement; reverse the settlement first.")
    if payment and payment["kind"] == "collection" and payment["unapplied_paise"]:
        credit = await account_balance(conn, "party_credit", payment["party_id"])
        if credit < payment["unapplied_paise"]:
            problems.append("Part of this receipt's credit was already applied to other dues.")
    if ret:
        lot = await fetch_one(conn, "SELECT status FROM lot WHERE id = :id", {"id": ret["lot_id"]})
        if lot and lot["status"] == "closed":
            problems.append("The lot is closed.")
    await _blocked(problems)

    ws = ctx.workspace_id
    await execute(
        conn,
        "INSERT INTO money_reversal (workspace_id, id, original_event_id, reversal_event_id, original_kind) "
        "VALUES (:ws, :id, :orig, :rev, :kind)",
        {"ws": ws, "id": uuid.uuid4(), "orig": original_event_id, "rev": reversal_event_id, "kind": kind},
    )
    if sale:
        await _amend_in(conn, ws, sale["lot_id"], sale["quantity"], reversal_event_id)
    for arrival in arrivals:
        await execute(
            conn,
            "INSERT INTO quantity_movement (workspace_id, id, lot_id, arrival_id, movement_type, quantity, "
            "business_event_id) VALUES (:ws, :id, :lot, :arr, 'amend_out', :q, :ev)",
            {
                "ws": ws,
                "id": uuid.uuid4(),
                "lot": arrival["lot_id"],
                "arr": arrival["id"],
                "q": arrival["quantity"],
                "ev": reversal_event_id,
            },
        )
        await execute(conn, "UPDATE lot SET version = version + 1 WHERE id = :id", {"id": arrival["lot_id"]})
    if ret:
        await _amend_in(conn, ws, ret["lot_id"], ret["quantity"], reversal_event_id)
    return await mirrored_lines(conn, original_event_id)


async def _amend_in(conn: AsyncConnection, ws: UUID, lot_id: UUID, quantity: Any, event_id: UUID) -> None:
    await execute(
        conn,
        "INSERT INTO quantity_movement (workspace_id, id, lot_id, movement_type, quantity, business_event_id) "
        "VALUES (:ws, :id, :lot, 'amend_in', :q, :ev)",
        {"ws": ws, "id": uuid.uuid4(), "lot": lot_id, "q": quantity, "ev": event_id},
    )
    await execute(conn, "UPDATE lot SET version = version + 1 WHERE id = :id", {"id": lot_id})


async def mirrored_lines(conn: AsyncConnection, event_id: UUID) -> list[Line]:
    rows = await fetch_all(
        conn,
        """
        SELECT jl.account, jl.debit_paise, jl.credit_paise, jl.party_id, p.short_ref
        FROM journal_line jl JOIN journal j ON j.id = jl.journal_id
        LEFT JOIN party p ON p.id = jl.party_id
        WHERE j.business_event_id = :ev ORDER BY jl.line_no
        """,
        {"ev": event_id},
    )
    return [
        Line(
            r["account"],
            debit_paise=int(r["credit_paise"]),
            credit_paise=int(r["debit_paise"]),
            party_id=r["party_id"],
            party_ref=r["short_ref"],
        )
        for r in rows
    ]
