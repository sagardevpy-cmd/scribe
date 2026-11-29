from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from app.config import sqlalchemy_url

_SCOPE_SQL = text("SELECT set_config('app.workspace_id', :ws, true), set_config('app.user_id', :uid, true)")


def create_engine(url: str, pool_size: int = 5) -> AsyncEngine:
    return create_async_engine(sqlalchemy_url(url), pool_size=pool_size, max_overflow=pool_size, pool_pre_ping=True)


async def set_scope(conn: AsyncConnection, *, workspace_id: UUID | None, user_id: UUID | None) -> None:
    """Transaction-local scope; reverts automatically at commit/rollback so pooled connections never keep it."""
    await conn.execute(
        _SCOPE_SQL,
        {"ws": str(workspace_id) if workspace_id else "", "uid": str(user_id) if user_id else ""},
    )


async def set_local(conn: AsyncConnection, name: str, value: str) -> None:
    await conn.execute(text("SELECT set_config(:n, :v, true)"), {"n": name, "v": value})


@asynccontextmanager
async def scoped_transaction(
    engine: AsyncEngine, *, workspace_id: UUID | None, user_id: UUID | None
) -> AsyncIterator[AsyncConnection]:
    async with engine.begin() as conn:
        await set_scope(conn, workspace_id=workspace_id, user_id=user_id)
        yield conn


def jsonb(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


async def fetch_one(conn: AsyncConnection, sql: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
    row = (await conn.execute(text(sql), params or {})).mappings().first()
    return dict(row) if row is not None else None


async def fetch_all(conn: AsyncConnection, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    return [dict(r) for r in (await conn.execute(text(sql), params or {})).mappings().all()]


async def execute(conn: AsyncConnection, sql: str, params: dict[str, Any] | None = None) -> None:
    await conn.execute(text(sql), params or {})


async def scalar(conn: AsyncConnection, sql: str, params: dict[str, Any] | None = None) -> Any:
    return (await conn.execute(text(sql), params or {})).scalar()
