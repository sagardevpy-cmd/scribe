from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncEngine

from app.config import Settings
from app.errors import not_authenticated, not_found, validation
from app.identity import Actor, resolve_session
from app.passwords import PasswordHasherPort
from app.security import SESSION_COOKIE
from app.sms import SmsAdapter


def get_engine(request: Request) -> AsyncEngine:
    return request.app.state.engine


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_sms(request: Request) -> SmsAdapter | None:
    return request.app.state.sms


def get_passwords(request: Request) -> PasswordHasherPort:
    return request.app.state.passwords


async def optional_actor(request: Request) -> Actor | None:
    if not hasattr(request.state, "actor"):
        request.state.actor = await resolve_session(request.app.state.engine, request.cookies.get(SESSION_COOKIE))
    return request.state.actor


async def current_actor(actor: Annotated[Actor | None, Depends(optional_actor)]) -> Actor:
    if actor is None:
        raise not_authenticated()
    return actor


def workspace_header(x_workspace_id: Annotated[str | None, Header()] = None) -> UUID:
    if not x_workspace_id:
        raise validation({"X-Workspace-Id": "Select a business."})
    try:
        return UUID(x_workspace_id)
    except ValueError as exc:
        raise validation({"X-Workspace-Id": "Invalid business id."}) from exc


def as_uuid(value: str, what: str = "Record") -> UUID:
    try:
        return UUID(value)
    except ValueError as exc:
        raise not_found(what) from exc


def client_ip(request: Request) -> str:
    settings: Settings = request.app.state.settings
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            # Leftmost entries are client-controlled; trust only what our own proxies appended.
            hops = [h.strip() for h in forwarded.split(",") if h.strip()]
            if hops:
                return hops[max(len(hops) - settings.trusted_proxy_hops, 0)]
    return request.client.host if request.client else "unknown"


EngineDep = Annotated[AsyncEngine, Depends(get_engine)]
SettingsDep = Annotated[Settings, Depends(get_settings_dep)]
ActorDep = Annotated[Actor, Depends(current_actor)]
OptionalActorDep = Annotated[Actor | None, Depends(optional_actor)]
WorkspaceDep = Annotated[UUID, Depends(workspace_header)]
SmsDep = Annotated[SmsAdapter | None, Depends(get_sms)]
PasswordsDep = Annotated[PasswordHasherPort, Depends(get_passwords)]
