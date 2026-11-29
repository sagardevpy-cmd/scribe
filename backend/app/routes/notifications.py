from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query

from app.dayclose import notifications as svc
from app.deps import ActorDep, EngineDep, as_uuid

router = APIRouter(prefix="/api")


def _ws(x_workspace_id: str | None) -> UUID | None:
    return as_uuid(x_workspace_id, "Business") if x_workspace_id else None


@router.get("/notifications")
async def list_notifications(
    engine: EngineDep,
    actor: ActorDep,
    x_workspace_id: Annotated[str | None, Header()] = None,
    unread_only: bool = Query(False),
) -> dict:
    return await svc.list_notifications(engine, actor, _ws(x_workspace_id), unread_only=unread_only)


@router.post("/notifications/read-all")
async def read_all(engine: EngineDep, actor: ActorDep, x_workspace_id: Annotated[str | None, Header()] = None) -> dict:
    return await svc.mark_all_read(engine, actor, _ws(x_workspace_id))


@router.post("/notifications/{notification_id}/read")
async def read_one(
    notification_id: str, engine: EngineDep, actor: ActorDep, x_workspace_id: Annotated[str | None, Header()] = None
) -> dict:
    return await svc.mark_read(engine, actor, _ws(x_workspace_id), as_uuid(notification_id, "Notification"))
