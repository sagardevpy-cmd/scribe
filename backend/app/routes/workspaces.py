from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from app.deps import ActorDep, EngineDep, SettingsDep, WorkspaceDep, as_uuid
from app.domain import staff, workspaces
from app.domain.account import build_me

router = APIRouter(prefix="/api")


@router.post("/workspaces", status_code=201)
async def create_workspace(engine: EngineDep, actor: ActorDep, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return await workspaces.create_workspace(engine, actor, body)


@router.get("/workspaces/{workspace_id}")
async def get_workspace(workspace_id: str, engine: EngineDep, actor: ActorDep) -> dict[str, Any]:
    return await workspaces.get_workspace(engine, actor, as_uuid(workspace_id, "Business"))


@router.patch("/workspaces/{workspace_id}/settings")
async def patch_settings(
    workspace_id: str, engine: EngineDep, actor: ActorDep, body: dict[str, Any] = Body(...)
) -> dict[str, Any]:
    return await workspaces.patch_settings(engine, actor, as_uuid(workspace_id, "Business"), body)


@router.get("/workspaces/{workspace_id}/memberships")
async def list_memberships(workspace_id: str, engine: EngineDep, actor: ActorDep) -> dict[str, Any]:
    return await staff.list_memberships(engine, actor, as_uuid(workspace_id, "Business"))


@router.post("/invites", status_code=201)
async def create_invite(
    engine: EngineDep,
    settings: SettingsDep,
    actor: ActorDep,
    workspace_id: WorkspaceDep,
    body: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    return await staff.create_invite(engine, settings, actor, workspace_id, body)


@router.post("/invites/{token}/accept")
async def accept_invite(token: str, engine: EngineDep, actor: ActorDep) -> dict[str, Any]:
    await staff.accept_invite(engine, actor, token)
    return await build_me(engine, actor)


@router.patch("/memberships/{membership_id}")
async def patch_membership(
    membership_id: str,
    engine: EngineDep,
    actor: ActorDep,
    workspace_id: WorkspaceDep,
    body: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    return await staff.patch_membership(engine, actor, workspace_id, as_uuid(membership_id, "Membership"), body)
