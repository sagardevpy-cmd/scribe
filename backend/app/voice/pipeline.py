"""Checkpointed voice/text turn: received -> media_ready -> transcribed -> interpreted -> drafted | clarification.

Each stage commits its result before the next starts, so a retry after a crash resumes from the last checkpoint.
Provider calls run outside database transactions; a provider failure never invents a transcript or a result.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.artifacts import LocalArtifactStore
from app.config import Settings
from app.db import execute, fetch_one, jsonb, scoped_transaction
from app.domain import drafts
from app.domain.draft_kinds import HANDLERS as DRAFT_HANDLERS
from app.errors import AppError
from app.identity import Actor
from app.voice.ingest import add_event
from app.voice.media import MAX_DURATION_MS, MediaError, normalise, sniff_audio
from app.voice.ports import ProviderError, TurnInput
from app.voice.runtime import get_providers
from app.voice.tools import MAX_INSTRUCTIONS, ToolScope

log = logging.getLogger("app.voice")

TERMINAL = ("drafted", "clarification", "rejected", "failed")
SALE_FIELDS = ("lot_id", "buyer_id", "quantity", "rate_rupees", "price_unit", "payment_mode", "amount_received_paise")
FIELD_LABELS = {
    "rate_rupees": "rate",
    "quantity": "quantity",
    "payment_mode": "payment mode (udhaar/cash/UPI/bank)",
    "buyer": "buyer",
    "lot": "farmer and crop (lot)",
}
TOO_LONG = "Please send a shorter note (30 seconds or less). The original recording is kept."


class _Turn:
    def __init__(self, engine: AsyncEngine, settings: Settings, job: dict[str, Any]):
        self.engine = engine
        self.settings = settings
        self.job = job
        self.workspace_id: UUID = job["workspace_id"]
        self.source_id = UUID(job["payload"]["source_id"])
        self.user_id = UUID(job["payload"]["actor_user_id"])

    def scope(self):  # type: ignore[no-untyped-def]
        return scoped_transaction(self.engine, workspace_id=self.workspace_id, user_id=self.user_id)

    async def load(self) -> dict[str, Any] | None:
        async with self.scope() as conn:
            return await fetch_one(conn, "SELECT * FROM source_message WHERE id = :id", {"id": self.source_id})

    async def advance(self, src: dict[str, Any], stage: str, state: str, **cols: Any) -> dict[str, Any]:
        sets = [
            "stage = :stage",
            "state = :state",
            "updated_at = now()",
            "stage_times = stage_times || jsonb_build_object(CAST(:stage AS text), now())",
        ]
        params: dict[str, Any] = {"stage": stage, "state": state, "id": self.source_id, "expected": src["stage"]}
        for key, value in cols.items():
            if key in ("clarification", "interpretation"):
                sets.append(f"{key} = CAST(:{key} AS jsonb)")
                params[key] = jsonb(value) if value is not None else None
            else:
                sets.append(f"{key} = :{key}")
                params[key] = value
        async with self.scope() as conn:
            row = await fetch_one(
                conn,
                f"UPDATE source_message SET {', '.join(sets)} WHERE id = :id AND stage = :expected RETURNING *",
                params,
            )
        if row is None:
            raise RuntimeError("source message changed concurrently")
        return row

    async def event(self, src: dict[str, Any], kind: str, body: dict[str, Any], key: str) -> None:
        async with self.scope() as conn:
            await add_event(
                conn,
                self.workspace_id,
                src["conversation_id"],
                self.user_id,
                kind,
                body,
                source_id=self.source_id,
                logical_key=f"{key}:{self.source_id}",
            )

    def actor(self, src: dict[str, Any]) -> Actor:
        return Actor(
            user_id=self.user_id,
            session_id=uuid.UUID(int=0),
            is_sample=src["actor_is_sample"],
            phone=None,
            display_name=None,
            preferred_language=None,
        )

    # stages -------------------------------------------------------------------------------------------------

    async def media(self, src: dict[str, Any]) -> dict[str, Any]:
        providers = get_providers(self.settings)
        store = LocalArtifactStore(self.settings.artifact_root)
        async with self.scope() as conn:
            _, data = await store.get(conn, src["artifact_id"])
        mime = sniff_audio(data) or src["content_type"]
        audio = await normalise(data, mime, providers.ffmpeg)
        if audio.duration_ms > MAX_DURATION_MS:
            src = await self.advance(
                src,
                "rejected",
                "too_long",
                duration_ms=audio.duration_ms,
                error_code="audio_too_long",
                error_message=TOO_LONG,
                clarification={"question": TOO_LONG, "missing_fields": [], "reason": "audio_too_long"},
            )
            await self.event(
                src,
                "error",
                {"code": "audio_too_long", "message": TOO_LONG, "duration_ms": audio.duration_ms},
                "rejected",
            )
            return src
        media_id = src["artifact_id"]
        if audio.converted:
            async with self.scope() as conn:
                art = await store.put(conn, self.workspace_id, audio.wav, "audio/wav", created_by=self.user_id)
                media_id = art["id"]
                return await self._advance_in(conn, src, "media_ready", "processing", audio.duration_ms, media_id)
        return await self.advance(
            src, "media_ready", "processing", duration_ms=audio.duration_ms, media_artifact_id=media_id
        )

    async def _advance_in(self, conn, src, stage, state, duration_ms, media_id):  # type: ignore[no-untyped-def]
        row = await fetch_one(
            conn,
            "UPDATE source_message SET stage = :stage, state = :state, duration_ms = :d, media_artifact_id = :m, "
            "updated_at = now(), stage_times = stage_times || jsonb_build_object(CAST(:stage AS text), now()) "
            "WHERE id = :id AND stage = :expected RETURNING *",
            {
                "stage": stage,
                "state": state,
                "d": duration_ms,
                "m": media_id,
                "id": self.source_id,
                "expected": src["stage"],
            },
        )
        if row is None:
            raise RuntimeError("source message changed concurrently")
        return row

    async def transcribe(self, src: dict[str, Any]) -> dict[str, Any]:
        providers = get_providers(self.settings)
        if providers.stt is None:
            raise ProviderError("sarvam", "Speech-to-text is not configured.", retryable=False)
        store = LocalArtifactStore(self.settings.artifact_root)
        async with self.scope() as conn:
            _, wav = await store.get(conn, src["media_artifact_id"])
        tr = await providers.stt.transcribe(wav, language_hint="unknown")
        async with self.scope() as conn:
            await execute(
                conn,
                """
                INSERT INTO transcript (workspace_id, id, source_message_id, actor_user_id, provider, model,
                                        provider_request_id, language_code, language_probability, text_body, raw,
                                        latency_ms)
                VALUES (:ws, :id, :src, :uid, :p, :m, :rid, :lang, :prob, :text, CAST(:raw AS jsonb), :lat)
                ON CONFLICT (workspace_id, source_message_id) DO NOTHING
                """,
                {
                    "ws": self.workspace_id,
                    "id": uuid.uuid4(),
                    "src": self.source_id,
                    "uid": self.user_id,
                    "p": tr.provider,
                    "m": tr.model,
                    "rid": tr.request_id,
                    "lang": tr.language_code,
                    "prob": tr.language_probability,
                    "text": tr.text,
                    "raw": jsonb(tr.raw),
                    "lat": tr.latency_ms,
                },
            )
        await self.event(
            src,
            "transcript",
            {"text": tr.text, "language_code": tr.language_code, "provider": tr.provider, "model": tr.model},
            "transcript",
        )
        if not tr.text.strip():
            q = "I could not hear any words in this note. Please record it again or type the entry."
            src = await self.advance(
                src,
                "clarification",
                "clarification",
                clarification={"question": q, "missing_fields": [], "reason": "empty_transcript"},
            )
            await self.event(src, "clarification", {"question": q, "missing_fields": []}, "clarification")
            return src
        return await self.advance(src, "transcribed", "processing")

    async def turn_text(self, src: dict[str, Any]) -> str:
        if src["kind"] == "text":
            return src["text_body"]
        async with self.scope() as conn:
            row = await fetch_one(
                conn, "SELECT text_body FROM transcript WHERE source_message_id = :id", {"id": self.source_id}
            )
        assert row is not None
        return row["text_body"]

    async def interpret(self, src: dict[str, Any]) -> dict[str, Any]:
        providers = get_providers(self.settings)
        if providers.interpreter is None:
            raise ProviderError("gemini", "The interpretation model is not configured.", retryable=False)
        turn = TurnInput(
            workspace_id=str(self.workspace_id),
            actor_user_id=str(self.user_id),
            conversation_id=str(src["conversation_id"]),
            source_id=str(self.source_id),
            text=await self.turn_text(src),
            reply_to_draft_id=str(src["reply_to_draft_id"]) if src["reply_to_draft_id"] else None,
        )
        scope = ToolScope(self.engine, self.actor(src), self.workspace_id)
        async with self.engine.connect() as lock_conn:
            key = {"k": f"conversation:{src['conversation_id']}"}
            await lock_conn.execute(text("SELECT pg_advisory_lock(hashtextextended(:k, 0))"), key)
            try:
                result = await providers.interpreter.interpret(turn, scope)
            finally:
                await lock_conn.execute(text("SELECT pg_advisory_unlock(hashtextextended(:k, 0))"), key)
                await lock_conn.commit()
        interpretation = {
            "reply": result.reply_text,
            "model": result.model,
            "latency_ms": result.latency_ms,
            "proposals": scope.proposals,
            "clarifications": scope.clarifications,
            "rejected_fields": scope.rejected_fields,
            "raw": result.raw,
            "drafted": {},
        }
        return await self.advance(src, "interpreted", "processing", interpretation=interpretation)

    async def draft(self, src: dict[str, Any]) -> dict[str, Any]:
        interp = dict(src["interpretation"])
        proposals: list[dict[str, Any]] = interp["proposals"]
        active = [p for p in proposals if not p.get("superseded")]
        if len(active) > MAX_INSTRUCTIONS:
            q = (
                f"This note has {len(active)} entries. Please split it into notes of at most "
                f"{MAX_INSTRUCTIONS} entries; nothing was recorded."
            )
            return await self._finish_clarification(src, {"question": q, "missing_fields": [], "reason": "too_many"})
        drafted: dict[str, str] = dict(interp.get("drafted") or {})
        questions: list[dict[str, Any]] = []
        actor = self.actor(src)
        for i, p in enumerate(proposals):
            if str(i) in drafted or p.get("superseded"):
                continue
            draft = None
            if p["intent"] == "sale":
                draft, question = await self._sale(actor, p)
                if question:
                    questions.append(question)
            elif p["intent"] == "party_create" and p["status"] == "ready":
                draft = await self._create(actor, "party_create", p["fields"], questions)
            if draft is not None:
                drafted[str(i)] = draft["id"]
                interp["drafted"] = drafted
                src = await self._record_draft(src, interp, draft)
        if not questions and interp.get("clarifications") and not drafted:
            first = interp["clarifications"][0]
            questions.append({"question": first["question"], "missing_fields": first.get("missing_fields", [])})
        if questions:
            merged = {
                "question": " ".join(q["question"] for q in questions),
                "missing_fields": sorted({f for q in questions for f in q.get("missing_fields", [])}),
                "candidates": {k: v for q in questions for k, v in (q.get("candidates") or {}).items()},
            }
            if interp.get("reply") and len(questions) == 1 and not questions[0].get("server_text"):
                merged["question"] = interp["reply"]
            return await self._finish_clarification(src, merged)
        if not drafted:
            q = interp.get("reply") or "I could not find a sale or party in this note. Please say it again."
            return await self._finish_clarification(src, {"question": q, "missing_fields": [], "reason": "no_intent"})
        if interp.get("reply"):
            await self.event(src, "assistant", {"text": interp["reply"]}, "assistant")
        return await self.advance(src, "drafted", "awaiting_confirmation")

    async def _record_draft(self, src: dict[str, Any], interp: dict[str, Any], draft: dict[str, Any]) -> dict:
        async with self.scope() as conn:
            row = await fetch_one(
                conn,
                "UPDATE source_message SET draft_ids = array_append(draft_ids, :d), "
                "interpretation = CAST(:i AS jsonb), updated_at = now() WHERE id = :id RETURNING *",
                {"d": UUID(draft["id"]), "i": jsonb(interp), "id": self.source_id},
            )
            await add_event(
                conn,
                self.workspace_id,
                src["conversation_id"],
                self.user_id,
                "draft",
                {
                    "draft_id": draft["id"],
                    "kind": draft["kind"],
                    "status": draft["status"],
                    "summary": (draft.get("preview") or {}).get("summary"),
                },
                source_id=self.source_id,
                logical_key=f"draft:{draft['id']}",
            )
        assert row is not None
        return row

    async def _create(
        self, actor: Actor, kind: str, raw: dict[str, Any], questions: list[dict[str, Any]]
    ) -> dict[str, Any] | None:
        try:
            return await drafts.create_draft(self.engine, actor, self.workspace_id, kind, raw)
        except AppError as exc:
            if exc.status in (403, 404):
                raise
            fields = list((exc.details or {}).get("fields", {}).keys())
            questions.append({"question": exc.message, "missing_fields": fields, "server_text": True})
            return None

    async def _sale(self, actor: Actor, p: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        missing = list(p["missing_fields"])
        ambiguities = p.get("ambiguities") or {}
        problems = p.get("problems") or {}
        fields = p["fields"]
        if ambiguities:
            names = "; ".join(
                f"{k}: " + ", ".join(f"{c.get('name') or c.get('farmer')} ({c['ref']})" for c in v)
                for k, v in ambiguities.items()
            )
            return None, {
                "question": f"Which one do you mean? {names}",
                "missing_fields": sorted(ambiguities),
                "candidates": ambiguities,
                "server_text": True,
            }
        if problems:
            return None, {
                "question": " ".join(problems.values()),
                "missing_fields": sorted(problems),
                "server_text": True,
            }
        if "sale" not in DRAFT_HANDLERS:
            return None, {
                "question": "Sale recording is not available yet on this server.",
                "missing_fields": [],
                "server_text": True,
            }
        raw = {k: fields[k] for k in SALE_FIELDS if k in fields}
        raw["source_message_id"] = str(self.source_id)
        if missing:
            if missing == ["rate_rupees"] and {"lot_id", "buyer_id", "quantity", "payment_mode"} <= set(fields):
                questions: list[dict[str, Any]] = []
                draft = await self._create(actor, "sale", raw, questions)
                if draft is not None and draft["status"] == "blocked":
                    return draft, self._missing_question(missing)
                if draft is not None:
                    return draft, None
            return None, self._missing_question(missing)
        questions = []
        draft = await self._create(actor, "sale", raw, questions)
        return draft, (questions[0] if questions else None)

    @staticmethod
    def _missing_question(missing: list[str]) -> dict[str, Any]:
        labels = ", ".join(FIELD_LABELS.get(m, m) for m in missing)
        return {"question": f"Please tell me the {labels}.", "missing_fields": missing}

    async def _finish_clarification(self, src: dict[str, Any], clarification: dict[str, Any]) -> dict[str, Any]:
        src = await self.advance(src, "clarification", "clarification", clarification=clarification)
        await self.event(src, "clarification", clarification, "clarification")
        return src

    async def fail(self, src: dict[str, Any], code: str, message: str, *, final: bool, provider: str | None) -> None:
        async with self.scope() as conn:
            await execute(
                conn,
                "UPDATE source_message SET state = :state, error_code = :code, error_message = :msg, "
                "stage = CASE WHEN :final THEN 'failed' ELSE stage END, updated_at = now() WHERE id = :id",
                {
                    "state": "failed" if final else "retry_scheduled",
                    "code": code,
                    "msg": message[:300],
                    "final": final,
                    "id": self.source_id,
                },
            )
            if final:
                await add_event(
                    conn,
                    self.workspace_id,
                    src["conversation_id"],
                    self.user_id,
                    "error",
                    {"code": code, "message": message, "provider": provider},
                    source_id=self.source_id,
                    logical_key=f"failed:{self.source_id}",
                )


async def process_voice_job(engine: AsyncEngine, settings: Settings, job: dict[str, Any]) -> None:
    turn = _Turn(engine, settings, job)
    src = await turn.load()
    if src is None or src["stage"] in TERMINAL:
        return
    try:
        if src["stage"] == "received":
            if src["kind"] == "audio":
                src = await turn.media(src)
            else:
                src = await turn.advance(src, "transcribed", "processing")
        if src["stage"] == "media_ready":
            src = await turn.transcribe(src)
        if src["stage"] == "transcribed":
            src = await turn.interpret(src)
        if src["stage"] == "interpreted":
            await turn.draft(src)
    except ProviderError as exc:
        final = not exc.retryable or job["attempts"] >= job["max_attempts"]
        code = "provider_unavailable" if exc.retryable else "provider_rejected"
        log.warning("voice job %s provider %s error (retryable=%s): %s", job["id"], exc.provider, exc.retryable, exc)
        await turn.fail(src, code, str(exc), final=final, provider=exc.provider)
        if not final:
            raise
    except MediaError as exc:
        final = not exc.retryable or job["attempts"] >= job["max_attempts"]
        await turn.fail(src, exc.code, str(exc), final=final, provider=None)
        if not final:
            raise
    except AppError as exc:
        await turn.fail(src, exc.code, exc.message, final=True, provider=None)


ENGINE_JOB_HANDLERS = {"voice_turn": process_voice_job}
