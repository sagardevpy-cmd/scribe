from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection

from app.db import fetch_all, fetch_one
from app.domain.normalize import like_escape, normalize_text
from app.domain.values import dec_str, iso_z

_STOCK_SQL = """
SELECT
  coalesce(sum(quantity) FILTER (WHERE movement_type = 'received'), 0)
    - coalesce(sum(quantity) FILTER (WHERE movement_type = 'amend_out' AND arrival_id IS NOT NULL), 0) AS received,
  coalesce(sum(CASE WHEN movement_type IN ('received', 'amend_in') THEN quantity ELSE -quantity END), 0) AS available
FROM quantity_movement WHERE lot_id = :lot
"""


async def lot_stock(conn: AsyncConnection, lot_id: UUID) -> tuple[Decimal, Decimal]:
    row = await fetch_one(conn, _STOCK_SQL, {"lot": lot_id})
    assert row is not None
    return Decimal(row["received"]), Decimal(row["available"])


async def load_lots(
    conn: AsyncConnection,
    ids: list[UUID] | None = None,
    *,
    status: str | None = None,
    q: str | None = None,
    pending_receipt_refs: dict[UUID, str] | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    where = ["TRUE"]
    params: dict[str, Any] = {"limit": limit}
    if ids is not None:
        where.append("l.id = ANY(:ids)")
        params["ids"] = list(ids)
    if status:
        where.append("l.status = :status")
        params["status"] = status
    norm = normalize_text(q)
    if norm:
        where.append(
            "(l.normalized_crop LIKE :pat OR lower(l.short_ref) LIKE :refpat OR p.normalized_name LIKE :pat "
            "OR p.normalized_original LIKE :pat OR lower(p.short_ref) LIKE :refpat)"
        )
        params["pat"] = f"%{like_escape(norm)}%"
        params["refpat"] = f"%{like_escape((q or '').strip().lower())}%"
    rows = await fetch_all(
        conn,
        f"""
        SELECT l.*, p.short_ref AS farmer_ref, p.display_name AS farmer_name,
               coalesce(s.received, 0) AS received, coalesce(s.available, 0) AS available
        FROM lot l
        JOIN party p ON p.workspace_id = l.workspace_id AND p.id = l.farmer_id
        LEFT JOIN LATERAL (
            SELECT coalesce(sum(quantity) FILTER (WHERE movement_type = 'received'), 0)
                     - coalesce(sum(quantity) FILTER (WHERE movement_type = 'amend_out' AND arrival_id IS NOT NULL), 0)
                     AS received,
                   sum(CASE WHEN movement_type IN ('received', 'amend_in') THEN quantity ELSE -quantity END)
                     AS available
            FROM quantity_movement m WHERE m.lot_id = l.id
        ) s ON TRUE
        WHERE {" AND ".join(where)}
        ORDER BY l.created_at DESC
        LIMIT :limit
        """,
        params,
    )
    lot_ids = [r["id"] for r in rows]
    arrivals = await fetch_all(
        conn,
        """
        SELECT a.id, a.lot_id, a.quantity, a.confirmed_at, a.business_event_id, r.short_ref AS receipt_ref
        FROM arrival a
        LEFT JOIN confirmation_receipt r ON r.business_event_id = a.business_event_id
        WHERE a.lot_id = ANY(:ids)
        ORDER BY a.confirmed_at, a.id
        """,
        {"ids": lot_ids},
    )
    pending = pending_receipt_refs or {}
    by_lot: dict[UUID, list[dict[str, Any]]] = {i: [] for i in lot_ids}
    for a in arrivals:
        by_lot[a["lot_id"]].append(
            {
                "id": str(a["id"]),
                "quantity": dec_str(a["quantity"]),
                "confirmed_at": iso_z(a["confirmed_at"]),
                "receipt_ref": a["receipt_ref"] or pending.get(a["business_event_id"]),
            }
        )
    return [
        {
            "id": str(r["id"]),
            "short_ref": r["short_ref"],
            "farmer": {"id": str(r["farmer_id"]), "short_ref": r["farmer_ref"], "display_name": r["farmer_name"]},
            "crop": r["crop"],
            "unit": r["unit"],
            "status": r["status"],
            "received_quantity": dec_str(Decimal(r["received"])),
            "available_quantity": dec_str(Decimal(r["available"])),
            "arrivals": by_lot[r["id"]],
            "charge_snapshot": r["charge_snapshot"],
            "advance_context": r["advance_context"],
            "version": r["version"],
            "created_at": iso_z(r["created_at"]),
        }
        for r in rows
    ]


async def load_lot(conn: AsyncConnection, lot_id: UUID, **kw: Any) -> dict[str, Any] | None:
    lots = await load_lots(conn, [lot_id], **kw)
    return lots[0] if lots else None
