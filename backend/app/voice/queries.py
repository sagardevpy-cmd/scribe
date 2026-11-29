"""Actor-scoped reads for job status and the conversation timeline."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine

from app.context import workspace_transaction
from app.db import fetch_all, fetch_one
from app.domain.values import iso_z
from app.errors import not_found, validation
from app.identity import Actor

EVENT_PAGE = 100


def _reply(src: dict[str, Any]) -> str | None:
    """Server-generated assistant text only (never raw model output)."""
    if src["stage"] == "drafted":
        return (src["interpretation"] or {}).get("assistant_text")
    if src["clarification"]:
        return src["clarification"].get("question")
    return None


def _status(src: dict[str, Any], job: dict[str, Any] | None, transcript: dict[str, Any] | None) -> dict[str, Any]:
    error = None
    if src["error_code"]:
        error = {"code": src["error_code"], "message": src["error_message"]}
    return {
        "job_id": str(src["job_id"]),
        "source_id": str(src["id"]),
        "conversation_id": str(src["conversation_id"]),
        "kind": src["kind"],
        "channel": src["channel"],
        "stage": src["stage"],
        "state": src["state"],
        "attempts": job["attempts"] if job else 0,
        "next_attempt_at": iso_z(job["next_attempt_at"]) if job and src["state"] == "retry_scheduled" else None,
        "duration_ms": src["duration_ms"],
        "transcript": (
            {
                "text": transcript["text_body"],
                "language_code": transcript["language_code"],
                "provider": transcript["provider"],
                "model": transcript["model"],
            }
            if transcript
            else None
        ),
        "clarification": src["clarification"],
        "reply": _reply(src),
        "error": error,
        "draft_ids": [str(d) for d in src["draft_ids"] or []],
        "received_at": iso_z(src["received_at"]),
        "updated_at": iso_z(src["updated_at"]),
    }


async def job_status(engine: AsyncEngine, actor: Actor, workspace_id: UUID, job_id: UUID) -> dict[str, Any]:
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        src = await fetch_one(conn, "SELECT * FROM source_message WHERE job_id = :id", {"id": job_id})
        if src is None:
            raise not_found("Job")
        job = await fetch_one(conn, "SELECT attempts, next_attempt_at, state FROM job WHERE id = :id", {"id": job_id})
        transcript = await fetch_one(conn, "SELECT * FROM transcript WHERE source_message_id = :id", {"id": src["id"]})
        return _status(src, job, transcript)


async def current_conversation(engine: AsyncEngine, actor: Actor, workspace_id: UUID) -> dict[str, Any]:
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        row = await fetch_one(conn, "SELECT id FROM conversation WHERE actor_user_id = :uid", {"uid": actor.user_id})
        return {"conversation_id": str(row["id"]) if row else None}


async def conversation_events(
    engine: AsyncEngine, actor: Actor, workspace_id: UUID, conversation_id: UUID, cursor: str | None
) -> dict[str, Any]:
    after = 0
    if cursor:
        if not cursor.isdigit() or len(cursor) > 18:
            raise validation({"cursor": "Invalid cursor."})
        after = int(cursor)
    async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
        conv = await fetch_one(conn, "SELECT id FROM conversation WHERE id = :id", {"id": conversation_id})
        if conv is None:
            raise not_found("Conversation")
        rows = await fetch_all(
            conn,
            "SELECT * FROM conversation_event WHERE conversation_id = :id AND seq > :after ORDER BY seq LIMIT :n",
            {"id": conversation_id, "after": after, "n": EVENT_PAGE},
        )
    items = [
        {
            "id": str(r["id"]),
            "seq": str(r["seq"]),
            "kind": r["kind"],
            "source_id": str(r["source_message_id"]) if r["source_message_id"] else None,
            "body": r["body"],
            "created_at": iso_z(r["created_at"]),
        }
        for r in rows
    ]
    return {"items": items, "next_cursor": items[-1]["seq"] if items else (cursor or "0")}
