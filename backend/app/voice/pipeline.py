"""Checkpointed voice/text turn: received -> media_ready -> transcribed -> interpreted -> drafted | clarification.

Each stage commits its result before the next starts, so a retry after a crash resumes from the last checkpoint.
Provider calls run outside database transactions; a provider failure never invents a transcript or a result.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncEngine

from app.artifacts import build_artifact_store
from app.config import Settings
from app.db import execute, fetch_all, fetch_one, jsonb, scoped_transaction
from app.domain import drafts
from app.domain.draft_kinds import HANDLERS as DRAFT_HANDLERS
from app.domain.normalize import normalize_text
from app.errors import AppError
from app.identity import Actor
from app.voice.ingest import add_event
from app.voice.media import MAX_DURATION_MS, MediaError, normalise, sniff_audio
from app.voice.ports import ProviderError, TurnInput
from app.voice.replies import NEUTRAL_QUESTION, guard_question, turn_reply_text
from app.voice.resume import resume_pending_sales
from app.voice.runtime import get_providers
from app.voice.tools import MAX_INSTRUCTIONS, ToolScope

log = logging.getLogger("app.voice")

TURN_LEASE_POLL_SECONDS = 0.25
DUPLICATE_WINDOW = timedelta(minutes=10)
KOLKATA = ZoneInfo("Asia/Kolkata")
YES_ANOTHER = re.compile(
    r"^\s*(haan|han|ha|haa|yes|ji\s*haan)\b[\s,!.]*(ek\s*aur|aur\s*ek|another|one\s*more)\b", re.IGNORECASE
)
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


def _same_value(a: Any, b: Any) -> bool:
    try:
        return Decimal(str(a)) == Decimal(str(b))
    except (InvalidOperation, ValueError):
        return a == b


class _Turn:
    def __init__(self, engine: AsyncEngine, settings: Settings, job: dict[str, Any]):
        self.engine = engine
        self.settings = settings
        self.job = job
        self.workspace_id: UUID = job["workspace_id"]
        self.source_id = UUID(job["payload"]["source_id"])
        self.user_id = UUID(job["payload"]["actor_user_id"])
        # A duplicate claim of the same job (other worker or later attempt) gets a different holder key and
        # cannot take over an in-flight turn until that lease expires.
        self.received_at: Any = None
        self.turn_holder = uuid.uuid5(
            uuid.NAMESPACE_URL, f"voice-turn:{job['id']}:{job.get('leased_by', '')}:{job.get('attempts', 0)}"
        )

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
        store = build_artifact_store(self.settings)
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
        store = build_artifact_store(self.settings)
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

    async def acquire_turn_lease(self, conversation_id: UUID, lease_seconds: float) -> None:
        """Serialise model turns per conversation with a durable lease taken in short transactions.

        Waits (polling, no connection held) while another job's lease is live; an expired lease from a crashed
        worker is taken over.
        """
        deadline = time.monotonic() + lease_seconds + 5
        while True:
            async with self.scope() as conn:
                row = await fetch_one(
                    conn,
                    "UPDATE conversation SET turn_lease_holder = :job, "
                    "turn_lease_until = now() + make_interval(secs => :secs) "
                    "WHERE id = :id AND (turn_lease_until IS NULL OR turn_lease_until < now() "
                    "OR turn_lease_holder = :job) RETURNING id",
                    {"job": self.turn_holder, "secs": lease_seconds, "id": conversation_id},
                )
            if row is not None:
                return
            if time.monotonic() > deadline:
                raise ProviderError(
                    "gemini", "Another note in this conversation is still being processed.", retryable=True
                )
            await asyncio.sleep(TURN_LEASE_POLL_SECONDS)

    async def release_turn_lease(self, conversation_id: UUID) -> None:
        async with self.scope() as conn:
            await execute(
                conn,
                "UPDATE conversation SET turn_lease_holder = NULL, turn_lease_until = NULL "
                "WHERE id = :id AND turn_lease_holder = :job",
                {"id": conversation_id, "job": self.turn_holder},
            )

    async def _recent_sources(self, src: dict[str, Any]) -> list[dict[str, Any]]:
        async with self.scope() as conn:
            return await fetch_all(
                conn,
                """
                SELECT s.id, s.kind, s.text_body, s.draft_ids, s.stage, s.clarification, s.received_at,
                       t.text_body AS transcript_text
                FROM source_message s LEFT JOIN transcript t ON t.source_message_id = s.id
                WHERE s.id <> :id AND s.received_at > :since AND s.received_at <= :until
                ORDER BY s.received_at DESC LIMIT 50
                """,
                {"id": self.source_id, "since": src["received_at"] - DUPLICATE_WINDOW, "until": src["received_at"]},
            )

    async def duplicate_check(self, src: dict[str, Any], text: str) -> tuple[str, dict[str, Any] | None]:
        """Returns (text to interpret, clarification if this repeats a recent note that produced drafts).

        An explicit "haan, ek aur" right after a repeat question re-runs the earlier wording as a new entry.
        """
        if src["reply_to_draft_id"]:
            return text, None
        recent = await self._recent_sources(src)
        if YES_ANOTHER.match(text):
            for r in recent:
                clar = r["clarification"] or {}
                if clar.get("reason") == "possible_duplicate":
                    return r["transcript_text"] or r["text_body"] or text, None
                break
        norm = normalize_text(text)
        for r in recent:
            earlier = r["transcript_text"] or r["text_body"] or ""
            if r["draft_ids"] and norm and normalize_text(earlier) == norm:
                when = r["received_at"].astimezone(KOLKATA).strftime("%H:%M")
                return text, {
                    "question": (
                        f"This looks the same as your earlier note at {when}. Is this another sale? "
                        'Reply "haan, ek aur" to record another, or ignore this message.'
                    ),
                    "missing_fields": ["confirm_repeat"],
                    "reason": "possible_duplicate",
                    "candidates": {
                        "duplicate_of": [{"ref": str(r["id"]), "draft_ids": [str(d) for d in r["draft_ids"]]}]
                    },
                    "choices": ["haan, ek aur", "nahin"],
                }
        return text, None

    async def interpret(self, src: dict[str, Any]) -> dict[str, Any]:
        text, duplicate = await self.duplicate_check(src, await self.turn_text(src))
        if duplicate is not None:
            return await self._finish_clarification(src, duplicate)
        providers = get_providers(self.settings)
        if providers.interpreter is None:
            raise ProviderError("gemini", "The interpretation model is not configured.", retryable=False)
        turn = TurnInput(
            workspace_id=str(self.workspace_id),
            actor_user_id=str(self.user_id),
            conversation_id=str(src["conversation_id"]),
            source_id=str(self.source_id),
            text=text,
            reply_to_draft_id=str(src["reply_to_draft_id"]) if src["reply_to_draft_id"] else None,
        )
        scope = ToolScope(
            self.engine,
            self.actor(src),
            self.workspace_id,
            conversation_id=src["conversation_id"],
            reply_to_draft_id=src["reply_to_draft_id"],
            turn_text=text,
        )
        lease_seconds = self.settings.gemini_timeout_seconds + 30
        await self.acquire_turn_lease(src["conversation_id"], lease_seconds)
        try:
            # No transaction or connection is held while the model runs; tools open their own short ones.
            result = await providers.interpreter.interpret(turn, scope)
        finally:
            await self.release_turn_lease(src["conversation_id"])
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
        actions: dict[str, str] = dict(interp.get("actions") or {})
        questions: list[dict[str, Any]] = []
        actor = self.actor(src)
        order = sorted(range(len(proposals)), key=lambda i: proposals[i]["intent"] != "party_create")
        for i in order:
            p = proposals[i]
            if str(i) in drafted or p.get("superseded"):
                continue
            draft = None
            action = "ready"
            if p["intent"] == "sale":
                party = self._new_buyer_draft(p, proposals, drafted)
                if party is not None:
                    question = await self._defer_sale(src, p, party)
                    drafted[str(i)] = "deferred"
                    interp["drafted"] = drafted
                    questions.append(question)
                    continue
                draft, question = await self._sale(actor, p)
                if question:
                    questions.append(question)
            elif p["intent"] == "party_create" and p["status"] == "ready":
                draft = await self._create(actor, "party_create", p["fields"], questions)
            elif p["intent"] in ("patch", "cancel"):
                draft, question = await self._patch_or_cancel(actor, p)
                action = "updated" if p["intent"] == "patch" else "cancelled"
                if question:
                    questions.append(question)
            if draft is not None:
                drafted[str(i)] = draft["id"]
                actions[draft["id"]] = action
                interp["drafted"] = drafted
                interp["actions"] = actions
                src = await self._record_draft(src, interp, draft)
        real_drafts = [d for d in drafted.values() if d != "deferred"]
        if not questions and interp.get("clarifications") and not drafted:
            # The model only signals which fields are missing; the wording is always a fixed server template.
            first = interp["clarifications"][0]
            known = [f for f in first.get("missing_fields", []) if f in FIELD_LABELS]
            questions.append(
                {
                    **(
                        self._missing_question(known) if known else {"question": NEUTRAL_QUESTION, "missing_fields": []}
                    ),
                    "server_text": True,
                }
            )
        if questions:
            merged = {
                "question": " ".join(q["question"] for q in questions),
                "missing_fields": sorted({f for q in questions for f in q.get("missing_fields", [])}),
                "candidates": {k: v for q in questions for k, v in (q.get("candidates") or {}).items()},
            }
            fallback = (
                self._missing_question(merged["missing_fields"])["question"]
                if merged["missing_fields"]
                else NEUTRAL_QUESTION
            )
            merged["question"] = guard_question(merged["question"], fallback)
            return await self._finish_clarification(src, merged)
        if not real_drafts:
            q = "I could not find a sale or party in this note. Please say it again."
            return await self._finish_clarification(src, {"question": q, "missing_fields": [], "reason": "no_intent"})
        loaded = await self._load_drafts(actor, real_drafts)
        text = turn_reply_text([(actions.get(d["id"], "ready"), d) for d in loaded])
        await self.event(src, "assistant", {"text": text, "generated": "server"}, "assistant")
        interp["assistant_text"] = text
        return await self.advance(src, "drafted", "awaiting_confirmation", interpretation=interp)

    @staticmethod
    def _new_buyer_draft(
        p: dict[str, Any], proposals: list[dict[str, Any]], drafted: dict[str, str]
    ) -> dict[str, Any] | None:
        """A sale whose only blocker is an unknown buyer, with a buyer party draft created in the same turn."""
        problems = p.get("problems") or {}
        if set(problems) != {"buyer"} or p.get("ambiguities"):
            return None
        mention = normalize_text((p.get("mentions") or {}).get("buyer") or "")
        buyers = [
            (proposals[int(i)], d)
            for i, d in drafted.items()
            if d != "deferred"
            and proposals[int(i)]["intent"] == "party_create"
            and "buyer" in proposals[int(i)]["fields"].get("roles", [])
        ]
        named = [
            b
            for b in buyers
            if mention
            and (
                mention in normalize_text(b[0]["fields"]["display_name"])
                or normalize_text(b[0]["fields"]["display_name"]) in mention
            )
        ]
        chosen = named or (buyers if len(buyers) == 1 else [])
        if len(chosen) != 1:
            return None
        return {"draft_id": chosen[0][1], "display_name": chosen[0][0]["fields"]["display_name"]}

    async def _defer_sale(self, src: dict[str, Any], p: dict[str, Any], party: dict[str, Any]) -> dict[str, Any]:
        fields = {k: p["fields"][k] for k in SALE_FIELDS if k in p["fields"] and k != "buyer_id"}
        fields["source_message_id"] = str(self.source_id)
        async with self.scope() as conn:
            await execute(
                conn,
                """
                INSERT INTO voice_pending_sale (workspace_id, id, actor_user_id, conversation_id, source_message_id,
                                                party_draft_id, party_role, sale_fields)
                VALUES (:ws, :id, :uid, :conv, :src, :party, 'buyer', CAST(:fields AS jsonb))
                """,
                {
                    "ws": self.workspace_id,
                    "id": uuid.uuid4(),
                    "uid": self.user_id,
                    "conv": src["conversation_id"],
                    "src": self.source_id,
                    "party": UUID(party["draft_id"]),
                    "fields": jsonb(fields),
                },
            )
        return {
            "question": (
                f"First confirm the new buyer {party['display_name']}. The sale will be drafted automatically "
                "after that (nothing is saved until you confirm it)."
            ),
            "missing_fields": ["confirm_new_buyer"],
            "server_text": True,
        }

    async def _patch_or_cancel(
        self, actor: Actor, p: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        if p["status"] != "ready":
            amb = (p.get("ambiguities") or {}).get("draft") or []
            if amb:
                listing = "; ".join(f"{c.get('summary') or c['kind']} ({c['ref'][:8]})" for c in amb)
                return None, {
                    "question": f"Which draft do you mean? {listing}",
                    "missing_fields": ["draft"],
                    "candidates": {"draft": amb},
                    "server_text": True,
                }
            problems = p.get("problems") or {"draft": "There is no open draft to change."}
            return None, {
                "question": " ".join(problems.values()),
                "missing_fields": sorted(problems),
                "server_text": True,
            }
        draft_id = UUID(p["draft_id"])
        try:
            if p["intent"] == "cancel":
                return await drafts.cancel_draft(self.engine, actor, draft_id, self.workspace_id), None
            body = {"expected_revision": p["expected_revision"], "patch": p["fields"]}
            return await drafts.patch_draft(self.engine, actor, draft_id, self.workspace_id, body), None
        except AppError as exc:
            if exc.status == 403:
                raise
            if exc.code == "stale_revision":
                # A retry after a crash: the patch already produced the next revision.
                current = await drafts.get_draft(self.engine, actor, draft_id, self.workspace_id)
                if current["revision"] == p["expected_revision"] + 1 and all(
                    _same_value(current["payload"].get(k), v) for k, v in p["fields"].items()
                ):
                    return current, None
            return None, {"question": exc.message, "missing_fields": ["draft"], "server_text": True}

    async def _load_drafts(self, actor: Actor, ids: list[str]) -> list[dict[str, Any]]:
        return [await drafts.get_draft(self.engine, actor, UUID(i), self.workspace_id) for i in ids]

    async def _record_draft(self, src: dict[str, Any], interp: dict[str, Any], draft: dict[str, Any]) -> dict:
        async with self.scope() as conn:
            row = await fetch_one(
                conn,
                "UPDATE source_message SET draft_ids = CASE WHEN CAST(:d AS uuid) = ANY(draft_ids) THEN draft_ids "
                "ELSE array_append(draft_ids, CAST(:d AS uuid)) END, "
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
            orphan = await self._orphan_draft(kind, raw)
            if orphan is not None:
                return await drafts.get_draft(self.engine, actor, orphan, self.workspace_id)
            return await drafts.create_draft(self.engine, actor, self.workspace_id, kind, raw)
        except AppError as exc:
            if exc.status in (403, 404):
                raise
            fields = list((exc.details or {}).get("fields", {}).keys())
            questions.append({"question": exc.message, "missing_fields": fields, "server_text": True})
            return None

    async def _orphan_draft(self, kind: str, raw: dict[str, Any]) -> UUID | None:
        """A draft this turn already created before a crash prevented recording it (same actor, kind and
        canonical payload, created after this note arrived, not linked to any source). Reusing it keeps draft
        creation idempotent per proposal across retries."""
        payload = DRAFT_HANDLERS[kind].normalize(raw)
        async with self.scope() as conn:
            row = await fetch_one(
                conn,
                """
                SELECT d.id FROM draft d
                WHERE d.created_by = :uid AND d.kind = :kind AND d.payload = CAST(:payload AS jsonb)
                  AND d.created_at >= :since
                  AND NOT EXISTS (SELECT 1 FROM source_message s WHERE d.id = ANY (s.draft_ids))
                ORDER BY d.created_at LIMIT 1
                """,
                {"uid": self.user_id, "kind": kind, "payload": jsonb(payload), "since": self.received_at},
            )
        return row["id"] if row else None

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
    turn.received_at = src["received_at"]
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
        code = exc.code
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


ENGINE_JOB_HANDLERS = {"voice_turn": process_voice_job, "voice_resume": resume_pending_sales}
