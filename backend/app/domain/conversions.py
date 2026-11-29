"""Explicitly recorded unit conversions (owner-confirmed, versioned). Nothing is ever inferred or guessed."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncConnection

from app.context import WorkspaceContext, audit
from app.db import execute, fetch_all, fetch_one
from app.domain.values import UNITS, ValueProblem, _decimal, dec_str, decimal_places, iso_z
from app.errors import validation


def conversion_out(r: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(r["id"]),
        "from_unit": r["from_unit"],
        "to_unit": r["to_unit"],
        "factor": dec_str(Decimal(r["factor"])),
        "provenance": r["provenance"],
        "version": r["version"],
        "created_at": iso_z(r["created_at"]),
    }


def normalize_conversion(raw: dict[str, Any]) -> dict[str, Any]:
    errors: dict[str, str] = {}
    for key in raw:
        if key not in ("from_unit", "to_unit", "factor", "provenance"):
            errors[key] = "Unknown field."
    from_unit, to_unit = raw.get("from_unit"), raw.get("to_unit")
    if from_unit not in UNITS:
        errors["from_unit"] = "Choose crate, peti, bag, kg or quintal."
    if to_unit not in UNITS:
        errors["to_unit"] = "Choose crate, peti, bag, kg or quintal."
    if from_unit == to_unit and from_unit in UNITS:
        errors["to_unit"] = "A conversion needs two different units."
    factor = None
    try:
        factor = _decimal(raw.get("factor"), "Factor")
        if factor <= 0 or decimal_places(factor) > 6:
            raise ValueProblem("Factor must be greater than zero with at most 6 decimal places.")
    except ValueProblem as exc:
        errors["factor"] = str(exc)
    provenance = raw.get("provenance")
    if not isinstance(provenance, str) or not provenance.strip() or len(provenance.strip()) > 500:
        errors["provenance"] = "Say how this conversion was established (for example: weighed 5 crates on 2026-11-29)."
    if errors:
        raise validation(errors)
    return {"from_unit": from_unit, "to_unit": to_unit, "factor": factor, "provenance": provenance.strip()}


async def record_conversion(conn: AsyncConnection, ctx: WorkspaceContext, raw: dict[str, Any]) -> dict[str, Any]:
    data = normalize_conversion(raw)
    await execute(
        conn,
        "SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))",
        {"k": f"unit-conversion:{ctx.workspace_id}:{data['from_unit']}:{data['to_unit']}"},
    )
    prev = await fetch_one(
        conn,
        "SELECT coalesce(max(version), 0) AS v FROM unit_conversion WHERE from_unit = :f AND to_unit = :t",
        {"f": data["from_unit"], "t": data["to_unit"]},
    )
    cid = uuid.uuid4()
    await execute(
        conn,
        """
        INSERT INTO unit_conversion (workspace_id, id, from_unit, to_unit, factor, provenance, version, created_by)
        VALUES (:ws, :id, :f, :t, :factor, :prov, :v, :by)
        """,
        {
            "ws": ctx.workspace_id,
            "id": cid,
            "f": data["from_unit"],
            "t": data["to_unit"],
            "factor": data["factor"],
            "prov": data["provenance"],
            "v": int(prev["v"] if prev else 0) + 1,
            "by": ctx.user_id,
        },
    )
    row = await fetch_one(conn, "SELECT * FROM unit_conversion WHERE id = :id", {"id": cid})
    assert row is not None
    out = conversion_out(row)
    await audit(conn, ctx, ctx.user_id, "unit_conversion.recorded", "unit_conversion", cid, after=out)
    return out


async def list_conversions(conn: AsyncConnection) -> list[dict[str, Any]]:
    rows = await fetch_all(conn, "SELECT * FROM unit_conversion ORDER BY from_unit, to_unit, version DESC")
    return [conversion_out(r) for r in rows]


async def current_conversion(conn: AsyncConnection, from_unit: str, to_unit: str) -> dict[str, Any] | None:
    """Latest recorded version for exactly this direction; the inverse direction is never derived."""
    return await fetch_one(
        conn,
        "SELECT * FROM unit_conversion WHERE from_unit = :f AND to_unit = :t ORDER BY version DESC LIMIT 1",
        {"f": from_unit, "t": to_unit},
    )
