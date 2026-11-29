from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Body

from app.context import workspace_transaction
from app.dayclose import amendments as _amendments  # noqa: F401  (registers amendment)
from app.dayclose import kinds as _kinds  # noqa: F401  (registers day_close, lot_carry, lot_close)
from app.dayclose import merge
from app.db import fetch_all, fetch_one
from app.deps import ActorDep, EngineDep, WorkspaceDep, as_uuid
from app.domain import drafts
from app.domain.lots import load_lot
from app.domain.values import iso_z, today_kolkata
from app.errors import not_found, validation

router = APIRouter(prefix="/api")


def _day_out(row: dict[str, Any] | None, d: date, snapshot: dict[str, Any] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "business_date": d.isoformat(),
        "status": row["status"] if row else "open",
        "closed_at": iso_z(row["closed_at"]) if row else None,
        "close_snapshot_hash": row["close_snapshot_hash"] if row else None,
    }
    if snapshot is not None:
        out["snapshot"] = snapshot["snapshot"]
        out["exceptions"] = snapshot["exceptions"]
        out["closed_by"] = str(snapshot["closed_by"])
        out["closed_by_name"] = snapshot.get("closed_by_name")
    else:
        out["closed_by_name"] = None
    return out


async def _day(engine: Any, actor: Any, workspace_id: Any, d: date) -> dict[str, Any]:
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        row = await fetch_one(conn, "SELECT * FROM business_day WHERE local_date = :d", {"d": d})
        snap = None
        if row is not None:
            snap = await fetch_one(
                conn,
                "SELECT snapshot, exceptions, closed_by FROM day_close_snapshot WHERE business_day_id = :id",
                {"id": row["id"]},
            )
        if snap is not None:
            from app.identity import public_users

            user = (await public_users(conn, [snap["closed_by"]])).get(snap["closed_by"]) or {}
            snap = {**snap, "closed_by_name": user.get("display_name") or user.get("phone_masked")}
        return _day_out(row, d, snap)


@router.get("/business-days/current")
async def current_day(engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep) -> dict:
    return await _day(engine, actor, workspace_id, today_kolkata())


@router.get("/business-days")
async def list_days(engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep) -> dict:
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        rows = await fetch_all(conn, "SELECT * FROM business_day ORDER BY local_date DESC LIMIT 60")
        return {"items": [_day_out(r, r["local_date"]) for r in rows]}


@router.get("/business-days/{business_date}")
async def get_day(business_date: str, engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep) -> dict:
    try:
        d = date.fromisoformat(business_date)
    except ValueError as exc:
        raise validation({"business_date": "Use YYYY-MM-DD."}) from exc
    return await _day(engine, actor, workspace_id, d)


@router.post("/day-close/drafts", status_code=201)
async def day_close_draft(
    engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep, body: dict[str, Any] = Body(default={})
) -> dict:
    return await drafts.create_draft(engine, actor, workspace_id, "day_close", body)


async def _lot_draft(engine: Any, actor: Any, workspace_id: Any, lot_id: str, kind: str, body: dict) -> dict:
    lid = as_uuid(lot_id, "Lot")
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        if await load_lot(conn, lid) is None:
            raise not_found("Lot")
    return await drafts.create_draft(engine, actor, workspace_id, kind, {**body, "lot_id": str(lid)})


@router.post("/lots/{lot_id}/carry/drafts", status_code=201)
async def carry_draft(
    lot_id: str, engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep, body: dict[str, Any] = Body(default={})
) -> dict:
    return await _lot_draft(engine, actor, workspace_id, lot_id, "lot_carry", body)


@router.post("/lots/{lot_id}/close/drafts", status_code=201)
async def close_lot_draft(
    lot_id: str, engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep, body: dict[str, Any] = Body(default={})
) -> dict:
    return await _lot_draft(engine, actor, workspace_id, lot_id, "lot_close", body)


@router.post("/amendments/drafts", status_code=201)
async def amendment_draft(
    engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep, body: dict[str, Any] = Body(...)
) -> dict:
    return await drafts.create_draft(engine, actor, workspace_id, "amendment", body)


@router.post("/parties/merge-drafts", status_code=201)
async def merge_draft(
    engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep, body: dict[str, Any] = Body(...)
) -> dict:
    return await drafts.create_draft(engine, actor, workspace_id, "party_merge", body)


@router.get("/party-merges")
async def party_merges(engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep) -> dict:
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        return {"items": await merge.list_merges(conn)}


@router.get("/parties/{party_id}/canonical")
async def canonical(party_id: str, engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep) -> dict:
    pid = as_uuid(party_id, "Party")
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        if await fetch_one(conn, "SELECT id FROM party WHERE id = :id", {"id": pid}) is None:
            raise not_found("Party")
        return {"party_id": str(pid), "canonical_party_id": str(await merge.canonical_party_id(conn, pid))}
