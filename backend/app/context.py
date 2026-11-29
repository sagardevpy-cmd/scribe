from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.db import execute, fetch_one, jsonb, set_scope
from app.errors import forbidden, not_found
from app.identity import Actor


@dataclass(frozen=True)
class WorkspaceContext:
    actor: Actor
    workspace_id: UUID
    membership_id: UUID
    role_preset: str
    capabilities: frozenset[str]
    is_sample: bool

    @property
    def user_id(self) -> UUID:
        return self.actor.user_id

    def require(self, capability: str) -> None:
        if capability not in self.capabilities:
            raise forbidden()


async def resolve_membership(
    conn: AsyncConnection, actor: Actor, workspace_id: UUID, *, lock: bool = False
) -> WorkspaceContext:
    """Verify current active membership, then apply the workspace scope for the rest of the transaction.

    The client-supplied workspace id only selects; it never grants. Sample users resolve only sample
    workspaces and real users only real ones.
    """
    await set_scope(conn, workspace_id=None, user_id=actor.user_id)
    row = await fetch_one(
        conn,
        f"""
        SELECT m.id, m.role_preset, m.capabilities, w.is_sample
        FROM membership m JOIN workspace w ON w.id = m.workspace_id
        WHERE m.workspace_id = :ws AND m.user_id = :uid AND m.status = 'active'
        {"FOR SHARE OF m" if lock else ""}
        """,
        {"ws": workspace_id, "uid": actor.user_id},
    )
    if row is None or row["is_sample"] != actor.is_sample:
        raise not_found("Business")
    await set_scope(conn, workspace_id=workspace_id, user_id=actor.user_id)
    return WorkspaceContext(
        actor=actor,
        workspace_id=workspace_id,
        membership_id=row["id"],
        role_preset=row["role_preset"],
        capabilities=frozenset(row["capabilities"]),
        is_sample=row["is_sample"],
    )


@asynccontextmanager
async def workspace_transaction(
    engine: AsyncEngine,
    actor: Actor,
    workspace_id: UUID,
    *,
    capability: str | None = None,
    lock_membership: bool = False,
) -> AsyncIterator[tuple[AsyncConnection, WorkspaceContext]]:
    async with engine.begin() as conn:
        ctx = await resolve_membership(conn, actor, workspace_id, lock=lock_membership)
        if capability:
            ctx.require(capability)
        yield conn, ctx


REF_FORMATS = {
    "farmer": ("F-", 0),
    "buyer": ("B-", 3),
    "lot": ("L-", 4),
    "receipt": ("R-", 4),
}
REF_START = {"farmer": 101, "buyer": 1, "lot": 1, "receipt": 1}


def format_ref(kind: str, n: int) -> str:
    prefix, width = REF_FORMATS[kind]
    return f"{prefix}{n:0{width}d}" if width else f"{prefix}{n}"


async def init_ref_counters(conn: AsyncConnection, workspace_id: UUID) -> None:
    for kind, start in REF_START.items():
        await execute(
            conn,
            "INSERT INTO short_ref_counter (workspace_id, kind, next_value) VALUES (:ws, :k, :n) "
            "ON CONFLICT DO NOTHING",
            {"ws": workspace_id, "k": kind, "n": start},
        )


async def next_ref(conn: AsyncConnection, workspace_id: UUID, kind: str) -> str:
    row = await fetch_one(
        conn,
        "UPDATE short_ref_counter SET next_value = next_value + 1 WHERE workspace_id = :ws AND kind = :k "
        "RETURNING next_value - 1 AS n",
        {"ws": workspace_id, "k": kind},
    )
    if row is None:
        raise RuntimeError(f"short ref counter missing for {kind}")
    return format_ref(kind, row["n"])


async def peek_ref(conn: AsyncConnection, workspace_id: UUID, kind: str) -> str | None:
    row = await fetch_one(
        conn,
        "SELECT next_value FROM short_ref_counter WHERE workspace_id = :ws AND kind = :k",
        {"ws": workspace_id, "k": kind},
    )
    return format_ref(kind, row["next_value"]) if row else None


async def audit(
    conn: AsyncConnection,
    ctx_or_ws: WorkspaceContext | UUID,
    actor_user_id: UUID | None,
    action: str,
    target_type: str,
    target_id: UUID | None,
    *,
    before: Any = None,
    after: Any = None,
    correlation_id: str | None = None,
) -> None:
    ws = ctx_or_ws.workspace_id if isinstance(ctx_or_ws, WorkspaceContext) else ctx_or_ws
    await execute(
        conn,
        """
        INSERT INTO audit_event (workspace_id, id, actor_user_id, action, target_type, target_id, before, after,
                                 correlation_id)
        VALUES (:ws, :id, :actor, :action, :tt, :tid, CAST(:before AS jsonb), CAST(:after AS jsonb), :corr)
        """,
        {
            "ws": ws,
            "id": uuid.uuid4(),
            "actor": actor_user_id,
            "action": action,
            "tt": target_type,
            "tid": target_id,
            "before": jsonb(before) if before is not None else None,
            "after": jsonb(after) if after is not None else None,
            "corr": correlation_id,
        },
    )
