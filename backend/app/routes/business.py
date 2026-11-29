from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Query

from app.context import audit, workspace_transaction
from app.db import execute
from app.deps import ActorDep, EngineDep, WorkspaceDep, as_uuid
from app.domain import drafts
from app.domain.lots import load_lot, load_lots
from app.domain.parties import ROLES, load_party, party_balances, search_parties
from app.errors import not_found, validation

router = APIRouter(prefix="/api")


@router.get("/drafts/{draft_id}")
async def get_draft(draft_id: str, engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep) -> dict:
    return await drafts.get_draft(engine, actor, as_uuid(draft_id, "Draft"), workspace_id)


@router.patch("/drafts/{draft_id}")
async def patch_draft(
    draft_id: str, engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep, body: dict[str, Any] = Body(...)
) -> dict:
    return await drafts.patch_draft(engine, actor, as_uuid(draft_id, "Draft"), workspace_id, body)


@router.post("/drafts/{draft_id}/confirm")
async def confirm_draft(
    draft_id: str, engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep, body: dict[str, Any] = Body(...)
) -> dict:
    return await drafts.confirm_draft(engine, actor, as_uuid(draft_id, "Draft"), workspace_id, body)


@router.post("/drafts/{draft_id}/cancel")
async def cancel_draft(draft_id: str, engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep) -> dict:
    return await drafts.cancel_draft(engine, actor, as_uuid(draft_id, "Draft"), workspace_id)


@router.get("/parties")
async def list_parties(
    engine: EngineDep,
    actor: ActorDep,
    workspace_id: WorkspaceDep,
    q: str | None = Query(None, max_length=120),
    role: str | None = Query(None),
    include_merged: bool = Query(False),
) -> dict:
    if role is not None and role not in ROLES:
        raise validation({"role": "Use farmer or buyer."})
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        items = await search_parties(conn, q, role)
        if not include_merged:
            from app.dayclose.merge import merged_away_ids

            hidden = await merged_away_ids(conn)
            items = [p for p in items if p["id"] not in hidden]
        return {"items": items}


@router.post("/parties/drafts", status_code=201)
async def party_draft(
    engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep, body: dict[str, Any] = Body(...)
) -> dict:
    return await drafts.create_draft(engine, actor, workspace_id, "party_create", body)


@router.get("/parties/{party_id}")
async def get_party(party_id: str, engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep) -> dict:
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        party = await load_party(conn, as_uuid(party_id, "Party"))
        if party is None:
            raise not_found("Party")
        return party


@router.get("/parties/{party_id}/balances")
async def get_balances(party_id: str, engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep) -> dict:
    pid = as_uuid(party_id, "Party")
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        if await load_party(conn, pid) is None:
            raise not_found("Party")
        from app.dayclose.merge import with_merged_balances

        return await with_merged_balances(conn, pid, await party_balances(conn, pid))


@router.post("/lots/drafts", status_code=201)
async def lot_draft(
    engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep, body: dict[str, Any] = Body(...)
) -> dict:
    return await drafts.create_draft(engine, actor, workspace_id, "lot_intake", body)


@router.post("/lots/{lot_id}/arrivals/drafts", status_code=201)
async def arrival_draft(
    lot_id: str, engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep, body: dict[str, Any] = Body(...)
) -> dict:
    lid = as_uuid(lot_id, "Lot")
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        if await load_lot(conn, lid) is None:
            raise not_found("Lot")
    return await drafts.create_draft(engine, actor, workspace_id, "lot_arrival", {**body, "lot_id": str(lid)})


@router.get("/lots")
async def list_lots(
    engine: EngineDep,
    actor: ActorDep,
    workspace_id: WorkspaceDep,
    status: str | None = Query(None),
    q: str | None = Query(None, max_length=120),
) -> dict:
    if status is not None and status not in ("intake_pending", "open", "ready_to_close", "closed"):
        raise validation({"status": "Unknown lot status."})
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        return {"items": await load_lots(conn, status=status, q=q)}


@router.get("/lots/{lot_id}")
async def get_lot(lot_id: str, engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep) -> dict:
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        lot = await load_lot(conn, as_uuid(lot_id, "Lot"))
        if lot is None:
            raise not_found("Lot")
        return lot


@router.post("/opening-balances/drafts", status_code=201)
async def opening_draft(
    engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep, body: dict[str, Any] = Body(...)
) -> dict:
    return await drafts.create_draft(engine, actor, workspace_id, "opening_balance", body)


@router.post("/opening-balances/none")
async def opening_none(
    engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep, body: dict[str, Any] = Body(...)
) -> dict:
    raw = body.get("party_id")
    if not isinstance(raw, str):
        raise validation({"party_id": "Choose the party."})
    pid = as_uuid(raw, "Party")
    async with workspace_transaction(engine, actor, workspace_id, capability="record_payments") as (conn, ctx):
        if await load_party(conn, pid) is None:
            raise not_found("Party")
        await execute(
            conn,
            """
            INSERT INTO party_opening_status (workspace_id, party_id, status, marked_none_at, marked_none_by)
            VALUES (:ws, :pid, 'known', now(), :uid)
            ON CONFLICT (workspace_id, party_id)
            DO UPDATE SET marked_none_at = now(), marked_none_by = :uid, updated_at = now()
            """,
            {"ws": workspace_id, "pid": pid, "uid": actor.user_id},
        )
        await audit(
            conn,
            ctx,
            actor.user_id,
            "opening_balance.marked_none",
            "party",
            pid,
            after={"opening_status": "known", "amount_paise": "0"},
        )
        from app.dayclose.merge import with_merged_balances

        return await with_merged_balances(conn, pid, await party_balances(conn, pid))
