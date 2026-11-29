from __future__ import annotations

from fastapi import APIRouter, Query

from app.deps import ActorDep, EngineDep, WorkspaceDep, as_uuid
from app.voice.queries import conversation_events, current_conversation

router = APIRouter(prefix="/api")


@router.get("/conversations/current")
async def get_current(engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep) -> dict:
    return await current_conversation(engine, actor, workspace_id)


@router.get("/conversations/{conversation_id}/events")
async def get_events(
    conversation_id: str,
    engine: EngineDep,
    actor: ActorDep,
    workspace_id: WorkspaceDep,
    cursor: str | None = Query(None, max_length=20),
) -> dict:
    return await conversation_events(engine, actor, workspace_id, as_uuid(conversation_id, "Conversation"), cursor)
