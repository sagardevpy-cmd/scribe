from __future__ import annotations

import uuid
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.context import resolve_membership
from app.db import execute, fetch_all, fetch_one, scalar, set_scope
from app.domain.values import iso_z
from app.errors import not_found
from app.identity import Actor


async def notify(
    conn: AsyncConnection,
    workspace_id: UUID,
    recipient_user_id: UUID,
    *,
    kind: str,
    title: str,
    body: str | None,
    logical_key: str,
    target_type: str | None = None,
    target_id: str | None = None,
) -> None:
    """Durable in-app notification; the logical key makes it idempotent per business."""
    await execute(
        conn,
        """
        INSERT INTO notification (workspace_id, id, recipient_user_id, kind, title, body, target_type, target_id,
                                  logical_key)
        VALUES (:ws, :id, :uid, :kind, :title, :body, :tt, :tid, :lk)
        ON CONFLICT (workspace_id, logical_key) DO NOTHING
        """,
        {
            "ws": workspace_id,
            "id": uuid.uuid4(),
            "uid": recipient_user_id,
            "kind": kind,
            "title": title,
            "body": body,
            "tt": target_type,
            "tid": target_id,
            "lk": logical_key,
        },
    )


async def notify_owners(
    conn: AsyncConnection, workspace_id: UUID, *, logical_key: str, exclude_user: UUID | None = None, **kw: Any
) -> int:
    owners = await fetch_all(
        conn,
        "SELECT user_id FROM membership WHERE workspace_id = :ws AND role_preset = 'owner' AND status = 'active'",
        {"ws": workspace_id},
    )
    n = 0
    for o in owners:
        if o["user_id"] == exclude_user:
            continue
        await notify(conn, workspace_id, o["user_id"], logical_key=f"{logical_key}:{o['user_id']}", **kw)
        n += 1
    return n


def _out(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "workspace_id": str(row["workspace_id"]),
        "kind": row["kind"],
        "title": row["title"],
        "body": row["body"],
        "created_at": iso_z(row["created_at"]),
        "read_at": iso_z(row["read_at"]),
        "target": {"type": row["target_type"], "id": row["target_id"]} if row["target_type"] else None,
    }


async def _enter(conn: AsyncConnection, actor: Actor, workspace_id: UUID | None) -> None:
    if workspace_id is not None:
        await resolve_membership(conn, actor, workspace_id)
    else:
        await set_scope(conn, workspace_id=None, user_id=actor.user_id)


async def list_notifications(
    engine: AsyncEngine, actor: Actor, workspace_id: UUID | None, *, unread_only: bool = False, limit: int = 100
) -> dict[str, Any]:
    async with engine.begin() as conn:
        await _enter(conn, actor, workspace_id)
        where = "recipient_user_id = :uid" + (" AND workspace_id = :ws" if workspace_id else "")
        params: dict[str, Any] = {"uid": actor.user_id, "ws": workspace_id, "limit": limit}
        rows = await fetch_all(
            conn,
            f"SELECT * FROM notification WHERE {where} {'AND read_at IS NULL' if unread_only else ''} "
            "ORDER BY created_at DESC, id LIMIT :limit",
            params,
        )
        unread = await scalar(conn, f"SELECT count(*) FROM notification WHERE {where} AND read_at IS NULL", params)
        return {"items": [_out(r) for r in rows], "unread_count": int(unread or 0)}


async def mark_read(engine: AsyncEngine, actor: Actor, workspace_id: UUID | None, notification_id: UUID) -> dict:
    async with engine.begin() as conn:
        await _enter(conn, actor, workspace_id)
        row = await fetch_one(
            conn,
            "UPDATE notification SET read_at = coalesce(read_at, now()) WHERE id = :id AND recipient_user_id = :uid "
            "RETURNING *",
            {"id": notification_id, "uid": actor.user_id},
        )
        if row is None:
            raise not_found("Notification")
        return _out(row)


async def mark_all_read(engine: AsyncEngine, actor: Actor, workspace_id: UUID | None) -> dict:
    async with engine.begin() as conn:
        await _enter(conn, actor, workspace_id)
        where = "recipient_user_id = :uid AND read_at IS NULL" + (" AND workspace_id = :ws" if workspace_id else "")
        rows = await fetch_all(
            conn,
            f"UPDATE notification SET read_at = now() WHERE {where} RETURNING id",
            {"uid": actor.user_id, "ws": workspace_id},
        )
        return {"marked": len(rows)}
