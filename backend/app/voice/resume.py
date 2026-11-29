"""Durable continuation of a sale that was waiting for a newly proposed buyer to be confirmed.

The receipt outbox hook enqueues a `voice_resume` job for every confirmed party draft; the job, running as the
draft's own actor, turns each waiting sale proposal into a sale draft with the new buyer id.
"""

from __future__ import annotations

import uuid
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.config import Settings
from app.db import execute, fetch_all, fetch_one, jsonb, scoped_transaction, set_local
from app.domain import drafts
from app.errors import AppError
from app.identity import Actor
from app.voice.ingest import add_event
from app.voice.replies import drafts_ready_text

JOB_KIND = "voice_resume"


async def on_receipt(conn: AsyncConnection, workspace_id: UUID, payload: dict[str, Any]) -> None:
    """Receipt outbox hook (runs in the outbox job's workspace transaction)."""
    if payload.get("kind") != "party_create" or not payload.get("receipt_id"):
        return
    rec = await fetch_one(
        conn,
        "SELECT r.draft_id, d.created_by FROM confirmation_receipt r JOIN draft d ON d.id = r.draft_id "
        "WHERE r.id = :id",
        {"id": UUID(payload["receipt_id"])},
    )
    if rec is None or rec["created_by"] is None:
        return
    # Look only under the draft creator's own actor scope (server-derived), then drop it again.
    await set_local(conn, "app.user_id", str(rec["created_by"]))
    waiting = await fetch_one(
        conn,
        "SELECT 1 AS ok FROM voice_pending_sale WHERE party_draft_id = :d AND state = 'waiting' LIMIT 1",
        {"d": rec["draft_id"]},
    )
    await set_local(conn, "app.user_id", "")
    if waiting is None:
        return
    await execute(
        conn,
        """
        INSERT INTO job (id, workspace_id, kind, payload, idempotency_key)
        VALUES (:id, :ws, :kind, CAST(:payload AS jsonb), :key)
        ON CONFLICT (idempotency_key) DO NOTHING
        """,
        {
            "id": uuid.uuid4(),
            "ws": workspace_id,
            "kind": JOB_KIND,
            "payload": jsonb({"receipt_id": payload["receipt_id"]}),
            "key": f"voice-resume:{payload['receipt_id']}",
        },
    )


async def resume_pending_sales(engine: AsyncEngine, settings: Settings, job: dict[str, Any]) -> None:
    ws = job["workspace_id"]
    async with scoped_transaction(engine, workspace_id=ws, user_id=None) as conn:
        rec = await fetch_one(
            conn,
            "SELECT r.draft_id, r.result, d.created_by FROM confirmation_receipt r "
            "JOIN draft d ON d.id = r.draft_id WHERE r.id = :id",
            {"id": UUID(job["payload"]["receipt_id"])},
        )
    if rec is None or rec["created_by"] is None:
        return
    party_id = ((rec["result"] or {}).get("party") or {}).get("id")
    if not party_id:
        return
    uid = rec["created_by"]
    async with scoped_transaction(engine, workspace_id=ws, user_id=uid) as conn:
        pending = await fetch_all(
            conn,
            "SELECT p.*, s.actor_is_sample FROM voice_pending_sale p "
            "JOIN source_message s ON s.id = p.source_message_id "
            "WHERE p.party_draft_id = :d AND p.state = 'waiting' ORDER BY p.created_at",
            {"d": rec["draft_id"]},
        )
    for row in pending:
        actor = Actor(uid, UUID(int=0), row["actor_is_sample"], None, None, None)
        await _resume_one(engine, ws, actor, row, party_id)


async def _resume_one(engine: AsyncEngine, ws: UUID, actor: Actor, row: dict[str, Any], party_id: str) -> None:
    raw = {**row["sale_fields"], "buyer_id": party_id}
    async with scoped_transaction(engine, workspace_id=ws, user_id=actor.user_id) as conn:
        existing = await fetch_one(
            conn,
            "SELECT id FROM draft WHERE created_by = :uid AND kind = 'sale' "
            "AND payload->>'source_message_id' = :src AND payload->>'buyer_id' = :buyer",
            {"uid": actor.user_id, "src": str(row["source_message_id"]), "buyer": party_id},
        )
    draft: dict[str, Any] | None = None
    error: str | None = None
    if existing is not None:
        draft = await drafts.get_draft(engine, actor, existing["id"], ws)
    else:
        try:
            draft = await drafts.create_draft(engine, actor, ws, "sale", raw)
        except AppError as exc:
            if exc.status in (403, 404):
                raise
            error = exc.message
    async with scoped_transaction(engine, workspace_id=ws, user_id=actor.user_id) as conn:
        await execute(
            conn,
            "UPDATE voice_pending_sale SET state = :state, sale_draft_id = :draft, error_message = :err, "
            "updated_at = now() WHERE id = :id AND state = 'waiting'",
            {
                "state": "drafted" if draft else "failed",
                "draft": UUID(draft["id"]) if draft else None,
                "err": error,
                "id": row["id"],
            },
        )
        if draft is None:
            await add_event(
                conn,
                ws,
                row["conversation_id"],
                actor.user_id,
                "clarification",
                {
                    "question": f"The new buyer is confirmed, but the sale could not be drafted: {error}",
                    "missing_fields": [],
                    "reason": "resume_failed",
                },
                source_id=row["source_message_id"],
                logical_key=f"resume-failed:{row['id']}",
            )
            return
        await execute(
            conn,
            "UPDATE source_message SET draft_ids = CASE WHEN CAST(:d AS uuid) = ANY(draft_ids) THEN draft_ids "
            "ELSE array_append(draft_ids, CAST(:d AS uuid)) END, updated_at = now() WHERE id = :id",
            {"d": draft["id"], "id": row["source_message_id"]},
        )
        await add_event(
            conn,
            ws,
            row["conversation_id"],
            actor.user_id,
            "draft",
            {
                "draft_id": draft["id"],
                "kind": draft["kind"],
                "status": draft["status"],
                "summary": (draft.get("preview") or {}).get("summary"),
                "resumed": True,
            },
            source_id=row["source_message_id"],
            logical_key=f"draft:{draft['id']}",
        )
        await add_event(
            conn,
            ws,
            row["conversation_id"],
            actor.user_id,
            "assistant",
            {"text": "New buyer confirmed. " + drafts_ready_text([draft]), "generated": "server"},
            source_id=row["source_message_id"],
            logical_key=f"resume:{row['id']}",
        )
