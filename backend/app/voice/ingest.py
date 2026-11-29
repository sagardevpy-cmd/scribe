"""Durable intake of authenticated user inputs (web audio/text now, WhatsApp later) into one source envelope.

`ingest_source` is the single entry point every channel uses: it stores the original privately, records the
source message, its conversation timeline entry and the processing job in one transaction, and replays the
same response for a repeated request identity with the same payload.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.artifacts import LocalArtifactStore
from app.context import workspace_transaction
from app.db import execute, fetch_one, jsonb
from app.errors import AppError, conflict, not_found, validation
from app.identity import Actor
from app.voice.media import MAX_AUDIO_BYTES, sniff_audio

JOB_KIND = "voice_turn"
JOB_MAX_ATTEMPTS = 5
MAX_TEXT_CHARS = 2000
SCHEMA_VERSION = 1
CHANNELS = ("web", "whatsapp", "sample")


@dataclass(frozen=True)
class SourceEnvelope:
    channel: str
    kind: str
    client_request_id: str | None = None
    provider_message_id: str | None = None
    text: str | None = None
    audio: bytes | None = None
    reply_to_draft_id: UUID | None = None
    provider_timestamp: datetime | None = None

    def payload_hash(self) -> str:
        h = hashlib.sha256()
        h.update(f"v{SCHEMA_VERSION}|{self.kind}|{self.reply_to_draft_id or ''}|".encode())
        if self.kind == "audio":
            h.update(self.audio or b"")
        else:
            h.update((self.text or "").encode())
        return h.hexdigest()


def _validate(env: SourceEnvelope) -> str | None:
    if env.channel not in CHANNELS:
        raise ValueError(f"unknown channel {env.channel}")
    if not (env.client_request_id or env.provider_message_id):
        raise validation({"client_request_id": "Required."})
    if env.client_request_id is not None and not 8 <= len(env.client_request_id) <= 200:
        raise validation({"client_request_id": "Use 8 to 200 characters."})
    if env.kind == "text":
        text = (env.text or "").strip()
        if not text:
            raise validation({"text": "Type the entry."})
        if len(text) > MAX_TEXT_CHARS:
            raise validation({"text": f"At most {MAX_TEXT_CHARS} characters."})
        return None
    if env.kind != "audio":
        raise ValueError(f"unknown kind {env.kind}")
    data = env.audio or b""
    if not data:
        raise validation({"file": "The recording is empty."})
    if len(data) > MAX_AUDIO_BYTES:
        raise AppError(
            413,
            "audio_too_large",
            "This recording is too large. Please send a shorter note (30 seconds or less).",
            {"max_bytes": MAX_AUDIO_BYTES},
        )
    mime = sniff_audio(data)
    if mime is None:
        raise AppError(
            415,
            "unsupported_audio",
            "This audio format is not supported. Record again or type the entry.",
            {"supported": ["webm", "ogg/opus", "mp4/aac", "wav", "mpeg"]},
        )
    return mime


def receipt_out(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "source_id": str(row["id"]),
        "job_id": str(row["job_id"]),
        "conversation_id": str(row["conversation_id"]),
        "state": "received",
    }


async def _existing(conn: AsyncConnection, actor: Actor, env: SourceEnvelope) -> dict[str, Any] | None:
    if env.client_request_id:
        return await fetch_one(
            conn,
            "SELECT id, job_id, conversation_id, payload_hash FROM source_message "
            "WHERE actor_user_id = :uid AND channel = :ch AND client_request_id = :crid",
            {"uid": actor.user_id, "ch": env.channel, "crid": env.client_request_id},
        )
    return await fetch_one(
        conn,
        "SELECT id, job_id, conversation_id, payload_hash FROM source_message "
        "WHERE channel = :ch AND provider_message_id = :pmid",
        {"ch": env.channel, "pmid": env.provider_message_id},
    )


def _replay(row: dict[str, Any], digest: str) -> dict[str, Any]:
    if row["payload_hash"] != digest:
        raise conflict(
            "idempotency_conflict",
            "This request id was already used for a different message.",
            {"source_id": str(row["id"])},
        )
    return receipt_out(row)


async def ensure_conversation(conn: AsyncConnection, workspace_id: UUID, actor_user_id: UUID) -> UUID:
    row = await fetch_one(
        conn,
        """
        INSERT INTO conversation (workspace_id, id, actor_user_id) VALUES (:ws, :id, :uid)
        ON CONFLICT (workspace_id, actor_user_id) DO UPDATE SET last_event_at = now()
        RETURNING id
        """,
        {"ws": workspace_id, "id": uuid.uuid4(), "uid": actor_user_id},
    )
    assert row is not None
    return row["id"]


async def add_event(
    conn: AsyncConnection,
    workspace_id: UUID,
    conversation_id: UUID,
    actor_user_id: UUID,
    kind: str,
    body: dict[str, Any],
    *,
    source_id: UUID | None = None,
    logical_key: str | None = None,
) -> None:
    await execute(
        conn,
        """
        INSERT INTO conversation_event (workspace_id, id, conversation_id, actor_user_id, source_message_id, kind,
                                        body, logical_key)
        VALUES (:ws, :id, :conv, :uid, :src, :kind, CAST(:body AS jsonb), :lk)
        ON CONFLICT (workspace_id, logical_key) DO NOTHING
        """,
        {
            "ws": workspace_id,
            "id": uuid.uuid4(),
            "conv": conversation_id,
            "uid": actor_user_id,
            "src": source_id,
            "kind": kind,
            "body": jsonb(body),
            "lk": logical_key,
        },
    )


async def ingest_source(
    engine: AsyncEngine,
    artifacts: LocalArtifactStore,
    actor: Actor,
    workspace_id: UUID,
    env: SourceEnvelope,
) -> dict[str, Any]:
    """Durably accept one input. Returns {"source_id","job_id","conversation_id","state":"received"}.

    Raises 409 idempotency_conflict when the same request identity carries different content.
    """
    mime = _validate(env)
    digest = env.payload_hash()
    try:
        return await _ingest(engine, artifacts, actor, workspace_id, env, mime, digest)
    except IntegrityError as exc:
        if "source_message_client_request" not in str(exc.orig) and "source_message_provider_message" not in str(
            exc.orig
        ):
            raise
        async with workspace_transaction(engine, actor, workspace_id) as (conn, _):
            row = await _existing(conn, actor, env)
        if row is None:
            raise
        return _replay(row, digest)


async def _ingest(
    engine: AsyncEngine,
    artifacts: LocalArtifactStore,
    actor: Actor,
    workspace_id: UUID,
    env: SourceEnvelope,
    mime: str | None,
    digest: str,
) -> dict[str, Any]:
    async with workspace_transaction(engine, actor, workspace_id, capability="record_sales") as (conn, ctx):
        if env.channel == "sample" and not ctx.is_sample:
            raise not_found("Business")
        row = await _existing(conn, actor, env)
        if row is not None:
            return _replay(row, digest)
        if env.reply_to_draft_id is not None:
            owned = await fetch_one(
                conn,
                "SELECT 1 AS ok FROM draft WHERE id = :id AND created_by = :uid",
                {"id": env.reply_to_draft_id, "uid": actor.user_id},
            )
            if owned is None:
                raise not_found("Draft")
        conversation_id = await ensure_conversation(conn, workspace_id, actor.user_id)
        artifact_id = None
        size = None
        if env.kind == "audio":
            assert env.audio is not None and mime is not None
            art = await artifacts.put(conn, workspace_id, env.audio, mime, created_by=actor.user_id)
            artifact_id = art["id"]
            size = art["size_bytes"]
        source_id = uuid.uuid4()
        job_id = uuid.uuid4()
        await execute(
            conn,
            """
            INSERT INTO source_message (workspace_id, id, conversation_id, actor_user_id, actor_is_sample, channel,
                                        kind, client_request_id, provider_message_id, payload_hash,
                                        reply_to_draft_id, text_body, artifact_id, content_type, size_bytes,
                                        provider_timestamp, schema_version, job_id, stage_times)
            VALUES (:ws, :id, :conv, :uid, :sample, :ch, :kind, :crid, :pmid, :hash, :reply, :text, :art, :ct,
                    :size, :pts, :sv, :job, CAST(:times AS jsonb))
            """,
            {
                "ws": workspace_id,
                "id": source_id,
                "conv": conversation_id,
                "uid": actor.user_id,
                "sample": ctx.is_sample,
                "ch": env.channel,
                "kind": env.kind,
                "crid": env.client_request_id,
                "pmid": env.provider_message_id,
                "hash": digest,
                "reply": env.reply_to_draft_id,
                "text": (env.text or "").strip() if env.kind == "text" else None,
                "art": artifact_id,
                "ct": mime,
                "size": size,
                "pts": env.provider_timestamp,
                "sv": SCHEMA_VERSION,
                "job": job_id,
                "times": jsonb({"received": datetime.now().astimezone().isoformat()}),
            },
        )
        await execute(
            conn,
            """
            INSERT INTO job (id, workspace_id, kind, payload, idempotency_key, max_attempts)
            VALUES (:id, :ws, :kind, CAST(:payload AS jsonb), :key, :max)
            """,
            {
                "id": job_id,
                "ws": workspace_id,
                "kind": JOB_KIND,
                "payload": jsonb({"source_id": str(source_id), "actor_user_id": str(actor.user_id)}),
                "key": f"voice:{source_id}",
                "max": JOB_MAX_ATTEMPTS,
            },
        )
        body: dict[str, Any] = {"channel": env.channel}
        if env.channel == "sample":
            body.update({"sample": True, "label": "Fictional sample input (not a real recording)"})
        if env.kind == "text":
            body["text"] = (env.text or "").strip()
        else:
            body.update({"content_type": mime, "size_bytes": size})
        if env.reply_to_draft_id:
            body["reply_to_draft_id"] = str(env.reply_to_draft_id)
        await add_event(
            conn,
            workspace_id,
            conversation_id,
            actor.user_id,
            "user_audio" if env.kind == "audio" else "user_text",
            body,
            source_id=source_id,
            logical_key=f"input:{source_id}",
        )
        return {
            "source_id": str(source_id),
            "job_id": str(job_id),
            "conversation_id": str(conversation_id),
            "state": "received",
        }
