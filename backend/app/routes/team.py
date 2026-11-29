from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from app.dayclose import preferences
from app.deps import ActorDep, EngineDep

router = APIRouter(prefix="/api")


@router.get("/preferences")
async def get_preferences(engine: EngineDep, actor: ActorDep) -> dict[str, Any]:
    return await preferences.get_preferences(engine, actor)


@router.patch("/preferences")
async def patch_preferences(engine: EngineDep, actor: ActorDep, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return await preferences.patch_preferences(engine, actor, body)
