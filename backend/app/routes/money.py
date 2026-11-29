from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from app.context import workspace_transaction
from app.deps import ActorDep, EngineDep, WorkspaceDep, as_uuid
from app.domain import drafts
from app.domain.accounting import party_ledger
from app.domain.conversions import list_conversions, record_conversion
from app.domain.lots import load_lot
from app.domain.parties import load_party
from app.domain.sales import load_sale
from app.errors import not_found

router = APIRouter(prefix="/api")


@router.post("/sales/drafts", status_code=201)
async def sale_draft(
    engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep, body: dict[str, Any] = Body(...)
) -> dict:
    return await drafts.create_draft(engine, actor, workspace_id, "sale", body)


@router.get("/sales/{sale_id}")
async def get_sale(sale_id: str, engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep) -> dict:
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        sale = await load_sale(conn, as_uuid(sale_id, "Sale"))
        if sale is None:
            raise not_found("Sale")
        return sale


@router.post("/collections/drafts", status_code=201)
async def collection_draft(
    engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep, body: dict[str, Any] = Body(...)
) -> dict:
    return await drafts.create_draft(engine, actor, workspace_id, "collection", body)


@router.post("/payouts/drafts", status_code=201)
async def payout_draft(
    engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep, body: dict[str, Any] = Body(...)
) -> dict:
    return await drafts.create_draft(engine, actor, workspace_id, "payout", body)


@router.post("/advances/drafts", status_code=201)
async def advance_draft(
    engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep, body: dict[str, Any] = Body(...)
) -> dict:
    return await drafts.create_draft(engine, actor, workspace_id, "advance", body)


@router.post("/cost-payments/drafts", status_code=201)
async def cost_payment_draft(
    engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep, body: dict[str, Any] = Body(...)
) -> dict:
    return await drafts.create_draft(engine, actor, workspace_id, "cost_payment", body)


@router.post("/settlements/drafts", status_code=201)
async def settlement_draft(
    engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep, body: dict[str, Any] = Body(...)
) -> dict:
    return await drafts.create_draft(engine, actor, workspace_id, "settlement", body)


@router.post("/lots/{lot_id}/returns/drafts", status_code=201)
async def return_draft(
    lot_id: str, engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep, body: dict[str, Any] = Body(...)
) -> dict:
    lid = as_uuid(lot_id, "Lot")
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        if await load_lot(conn, lid) is None:
            raise not_found("Lot")
    return await drafts.create_draft(engine, actor, workspace_id, "lot_return", {**body, "lot_id": str(lid)})


@router.get("/parties/{party_id}/ledger")
async def get_ledger(party_id: str, engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep) -> dict:
    pid = as_uuid(party_id, "Party")
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        party = await load_party(conn, pid)
        if party is None:
            raise not_found("Party")
        return {"party": party, **(await party_ledger(conn, pid))}


@router.post("/unit-conversions", status_code=201)
async def create_unit_conversion(
    engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep, body: dict[str, Any] = Body(...)
) -> dict:
    async with workspace_transaction(engine, actor, workspace_id, capability="manage_settings") as (conn, ctx):
        return await record_conversion(conn, ctx, body)


@router.get("/unit-conversions")
async def get_unit_conversions(engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep) -> dict:
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        return {"items": await list_conversions(conn)}
