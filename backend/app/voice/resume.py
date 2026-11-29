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
from app.voice.replies import drafts_ready_text, recorded_text

JOB_KIND = "voice_resume"


DOC_JOB_KIND = "voice_issue_document"


async def on_receipt(conn: AsyncConnection, workspace_id: UUID, payload: dict[str, Any]) -> None:
    """Receipt outbox hook (runs in the outbox job's workspace transaction). Enqueues follow-up work only when a
    voice turn is actually waiting on this confirmed draft."""
    kind = payload.get("kind")
    if kind not in ("party_create", "settlement") or not payload.get("receipt_id"):
        return
    rec = await fetch_one(
        conn,
        "SELECT r.draft_id, d.created_by FROM confirmation_receipt r JOIN draft d ON d.id = r.draft_id "
        "WHERE r.id = :id",
        {"id": UUID(payload["receipt_id"])},
    )
    if rec is None or rec["created_by"] is None:
        return
    table, column, job_kind, prefix = (
        ("voice_pending_sale", "party_draft_id", JOB_KIND, "voice-resume")
        if kind == "party_create"
        else ("voice_pending_document", "settlement_draft_id", DOC_JOB_KIND, "voice-document")
    )
    # Look only under the draft creator's own actor scope (server-derived), then drop it again.
    await set_local(conn, "app.user_id", str(rec["created_by"]))
    waiting = await fetch_one(
        conn, f"SELECT 1 AS ok FROM {table} WHERE {column} = :d AND state = 'waiting' LIMIT 1", {"d": rec["draft_id"]}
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
            "kind": job_kind,
            "payload": jsonb({"receipt_id": payload["receipt_id"]}),
            "key": f"{prefix}:{payload['receipt_id']}",
        },
    )


async def issue_pending_documents(engine: AsyncEngine, settings: Settings, job: dict[str, Any]) -> None:
    """After a settlement confirmed from a 'patti banao' note, issue the patti (rendering never posts money)."""
    from app.artifacts import build_artifact_store
    from app.documents import service as documents

    ws = job["workspace_id"]
    async with scoped_transaction(engine, workspace_id=ws, user_id=None) as conn:
        rec = await fetch_one(
            conn,
            "SELECT r.draft_id, d.created_by FROM confirmation_receipt r JOIN draft d ON d.id = r.draft_id "
            "WHERE r.id = :id",
            {"id": UUID(job["payload"]["receipt_id"])},
        )
    if rec is None or rec["created_by"] is None:
        return
    uid = rec["created_by"]
    async with scoped_transaction(engine, workspace_id=ws, user_id=uid) as conn:
        pending = await fetch_all(
            conn,
            "SELECT p.*, s.actor_is_sample FROM voice_pending_document p "
            "JOIN source_message s ON s.id = p.source_message_id "
            "WHERE p.settlement_draft_id = :d AND p.state = 'waiting' ORDER BY p.created_at",
            {"d": rec["draft_id"]},
        )
    for row in pending:
        actor = Actor(uid, UUID(int=0), row["actor_is_sample"], None, None, None)
        doc, error = None, None
        try:
            doc, _ = await documents.issue_statement(engine, build_artifact_store(settings), actor, ws, row["request"])
        except AppError as exc:
            if exc.status in (403, 404):
                raise
            error = exc.message
        async with scoped_transaction(engine, workspace_id=ws, user_id=uid) as conn:
            await execute(
                conn,
                "UPDATE voice_pending_document SET state = :state, document_id = :doc, error_message = :err, "
                "updated_at = now() WHERE id = :id AND state = 'waiting'",
                {
                    "state": "issued" if doc else "failed",
                    "doc": UUID(doc["id"]) if doc else None,
                    "err": error,
                    "id": row["id"],
                },
            )
            if doc is None:
                text = f"The settlement is saved, but the patti could not be issued: {error}"
            else:
                label = {"lot_patti": "Lot patti", "farmer_daily_patti": "Farmer daily patti"}.get(doc["type"], "Patti")
                text = f"Settlement confirmed. {label} ready: {doc['serial']} (revision {doc['revision']})."
                brief = {k: doc.get(k) for k in ("id", "serial", "type", "revision", "language")}
                await execute(
                    conn,
                    "UPDATE source_message SET interpretation = jsonb_set(coalesce(interpretation, '{}'::jsonb), "
                    "'{documents}', coalesce(interpretation->'documents', '[]'::jsonb) || CAST(:doc AS jsonb)), "
                    "updated_at = now() WHERE id = :id",
                    {"doc": jsonb([brief]), "id": row["source_message_id"]},
                )
            await add_event(
                conn,
                ws,
                row["conversation_id"],
                uid,
                "assistant",
                {"text": text, "generated": "server"},
                source_id=row["source_message_id"],
                logical_key=f"patti:{row['id']}",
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
        await _resume_one(engine, ws, actor, row, party_id, auto=settings.voice_auto_record)


async def _resume_one(
    engine: AsyncEngine, ws: UUID, actor: Actor, row: dict[str, Any], party_id: str, *, auto: bool = False
) -> None:
    kind, field = row["draft_kind"], row["party_field"]
    raw = {**row["sale_fields"], field: party_id}
    async with scoped_transaction(engine, workspace_id=ws, user_id=actor.user_id) as conn:
        existing = await fetch_one(
            conn,
            "SELECT d.id FROM draft d WHERE d.created_by = :uid AND d.kind = :kind "
            "AND d.payload->>:field = :party AND d.created_at >= :since "
            "AND NOT EXISTS (SELECT 1 FROM voice_pending_sale v WHERE v.sale_draft_id = d.id AND v.id <> :row) "
            "ORDER BY d.created_at LIMIT 1",
            {
                "uid": actor.user_id,
                "kind": kind,
                "field": field,
                "party": party_id,
                "since": row["created_at"],
                "row": row["id"],
            },
        )
    draft: dict[str, Any] | None = None
    error: str | None = None
    if existing is not None:
        draft = await drafts.get_draft(engine, actor, existing["id"], ws)
    else:
        try:
            draft = await drafts.create_draft(engine, actor, ws, kind, raw)
        except AppError as exc:
            if exc.status in (403, 404):
                raise
            error = exc.message
    receipt: dict[str, Any] | None = None
    if draft is not None and auto:
        from app.voice.autorecord import auto_confirm

        res = await auto_confirm(engine, actor, ws, UUID(draft["id"]))
        draft, receipt = res.draft, res.receipt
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
            "ELSE array_append(draft_ids, CAST(:d AS uuid)) END, "
            "interpretation = CASE WHEN interpretation ? 'parked' THEN jsonb_set(interpretation, '{parked}', "
            "  (SELECT coalesce(jsonb_agg(x), '[]'::jsonb) FROM jsonb_array_elements(interpretation->'parked') x "
            "   WHERE x->>'waiting_for_draft_id' IS DISTINCT FROM :party_draft)) ELSE interpretation END, "
            "updated_at = now() WHERE id = :id",
            {"d": draft["id"], "id": row["source_message_id"], "party_draft": str(row["party_draft_id"])},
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
            {
                "text": "New party saved. "
                + (recorded_text([(draft, receipt)]) if receipt else drafts_ready_text([draft])),
                "generated": "server",
            },
            source_id=row["source_message_id"],
            logical_key=f"resume:{row['id']}",
        )
