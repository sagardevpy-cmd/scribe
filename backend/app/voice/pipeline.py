"""Checkpointed voice/text turn: received -> media_ready -> transcribed -> interpreted -> drafted | clarification.

Each stage commits its result before the next starts, so a retry after a crash resumes from the last checkpoint.
Provider calls run outside database transactions; a provider failure never invents a transcript or a result.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import logging
import re
import time
import uuid
from contextvars import ContextVar
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine

from app.artifacts import build_artifact_store
from app.config import Settings
from app.db import execute, fetch_all, fetch_one, jsonb, scoped_transaction
from app.domain import drafts
from app.domain.accounting import live
from app.domain.draft_kinds import HANDLERS as DRAFT_HANDLERS
from app.domain.normalize import normalize_text
from app.errors import AppError
from app.identity import Actor
from app.voice.autorecord import auto_confirm, reverse_receipt
from app.voice.context import build_snapshot
from app.voice.ingest import add_event
from app.voice.media import MAX_DURATION_MS, MediaError, normalise, sniff_audio
from app.voice.ports import ProviderError, TurnInput
from app.voice.replies import (
    NEUTRAL_QUESTION,
    allowed_numbers,
    describe_proposal,
    execution_result,
    guard_question,
    recorded_text,
    turn_reply_text,
    validate_reply,
)
from app.voice.replies import (
    _draft_line as _draft_line_safe,
)
from app.voice.resume import issue_pending_documents, resume_pending_sales
from app.voice.runtime import get_providers
from app.voice.tools import MAX_INSTRUCTIONS, REPEAT_WORDS, ToolScope, name_skeleton, new_party_index

log = logging.getLogger("app.voice")

importlib.import_module("app.dayclose.amendments")  # registers the "amendment" draft kind
importlib.import_module("app.dayclose.merge")  # registers "party_merge"

TURN_LEASE_POLL_SECONDS = 0.25
# Short turn lease renewed while the turn runs, so a worker killed mid-turn frees the conversation within a minute.
TURN_LEASE_SECONDS = 60.0
DUPLICATE_WINDOW = timedelta(minutes=10)
KOLKATA = ZoneInfo("Asia/Kolkata")
YES_ANOTHER = re.compile(
    r"^\s*(haan|han|ha|haa|yes|ji\s*haan)\b[\s,!.]*(ek\s*aur|aur\s*ek|another|one\s*more)\b", re.IGNORECASE
)
ASKS_USER = re.compile(
    r"[?？؟]\s*$|बताइए|बताइये|बताएं|बताएँ|बताओ|बता दीजिए|जानना होगा|जानना है|चाहिए होगा|please (tell|say|confirm)"
    r"|tell me|which one|batayein|bataiye|batao|bata do|kaunsa|kaun sa",
    re.IGNORECASE,
)


def asks_user(text: str) -> bool:
    """A model reply with no tool outcome that asks the user for missing information is a clarification."""
    return bool(ASKS_USER.search(text.strip()))


TERMINAL = ("drafted", "clarification", "answered", "rejected", "failed")
SALE_FIELDS = ("lot_id", "buyer_id", "quantity", "rate_rupees", "price_unit", "payment_mode", "amount_received_paise")
FIELD_LABELS = {
    "rate_rupees": "rate",
    "quantity": "quantity",
    "payment_mode": "payment mode (udhaar/cash/UPI/bank)",
    "buyer": "buyer",
    "lot": "farmer and crop (lot)",
    "farmer": "farmer",
    "crop": "crop",
    "unit": "unit (crate/peti/bag/kg/quintal)",
    "amount": "amount",
    "mode": "payment mode (cash/UPI/bank)",
    "category": "cost type (labour or transport)",
    "transport_paise": "transport charge for this lot (₹, can be 0)",
    "labour_flat_paise": "labour charge for this lot (₹)",
    "advance_amount": "advance amount",
    "advance_context.amount_paise": "advance amount",
    "locality": "village/locality (a party with the same name exists)",
    "document": "document type (lot patti, daily patti or buyer statement)",
    "opening_kind": "whether this is a buyer due, farmer payable or farmer advance",
    "lot_id": "lot",
    "buyer_id": "buyer",
    "farmer_id": "farmer",
    "payment_mode_amount": "amount received",
}
# Blockers that are not questions for the user to answer.
MISSING_SENTENCES = {
    "pending_sources": "Some notes are still being processed; try again in a moment.",
    "failed_sources": "Some notes could not be processed; check them in the assistant or mark them excluded.",
    "pending_drafts": "Some drafts are still waiting for confirmation; confirm or cancel them first.",
    "lot_dispositions": "Some lots still have stock; sell, return or carry it before closing.",
    "charges": "Some lot charges are still missing; add them first.",
    "whatsapp_disabled": "WhatsApp delivery is turned off for this business.",
    "whatsapp_not_configured": "WhatsApp is not set up for this business.",
    "confirm_new_buyer": "Confirm the new buyer first.",
    "confirm_repeat": "Is this another entry?",
}
FIELD_LABELS.update(
    {
        "advance_ids": "which advances to recover",
        "excess_as_advance": "whether the extra amount is an advance",
        "draft": "draft you mean",
        "record": "saved record you mean",
        "correction": "corrected value",
        "party": "party",
        "party_to_keep": "party record to keep",
        "duplicate_party": "duplicate party record",
        "transport": "transport charge",
        "labour": "labour charge",
        "advance": "advance details",
        "patch": "detail to change",
        "subject": "lot or farmer to settle",
    }
)


def _humanize(field: str) -> str:
    text = field.split(".")[-1]
    for suffix in ("_paise", "_rupees", "_id"):
        text = text.removesuffix(suffix)
    return text.replace("_", " ").strip() or "missing detail"


TOO_LONG = "Please send a shorter note (30 seconds or less). The original recording is kept."


def _is_devanagari(text: str) -> bool:
    return any("\u0900" <= ch <= "\u097f" for ch in text)


_TURN_SOURCE: ContextVar[str | None] = ContextVar("voice_turn_source", default=None)
_LISTENING: set[int] = set()


def _ensure_turn_listener(engine: AsyncEngine) -> None:
    """Expose the in-flight voice turn's source id to SQL (transaction-local) so the day-close preview it creates
    does not count the very note that asked for it as a pending message."""
    key = id(engine.sync_engine)
    if key in _LISTENING:
        return
    _LISTENING.add(key)

    @event.listens_for(engine.sync_engine, "begin")
    def _turn_source(conn: Any) -> None:
        source = _TURN_SOURCE.get()
        if source:
            conn.exec_driver_sql("SELECT set_config('app.voice_turn_source', %(s)s, true)", {"s": source})


def _farmer_name(draft: dict[str, Any]) -> str:
    return ((draft.get("preview") or {}).get("farmer") or {}).get("display_name") or ""


PARTY_FIELDS = ("farmer_id", "buyer_id", "party_id")


def _party_identity(p: dict[str, Any], proposals: list[dict[str, Any]]) -> str | None:
    fields = p.get("fields") or {}
    for f in PARTY_FIELDS:
        if fields.get(f):
            return f"id:{fields[f]}"
    if p.get("depends_on") is not None:
        party = proposals[p["depends_on"]]["fields"]
        return f"new:{name_skeleton(party.get('display_name') or '')}"
    if p.get("party_mention"):
        return f"new:{name_skeleton(p['party_mention'])}"
    return None


SALE_CUES = re.compile(
    r"(रुपय|रुपए|rupay|rupee|rupaye|\brs\b|₹|\brate\b|भाव|bhav|बेच|bech|उधार|udhaar|udhar|नकद|nakad|naqad|"
    r"\bको\b|\bko\b)",
    re.IGNORECASE,
)
COST_CUES = re.compile(
    r"(हमाली|hamali|hammali|मजदूरी|मज़दूरी|majdoori|mazdoori|labour|labor|पल्लेदारी|palledari|transport|"
    r"ट्रांसपोर्ट|भाड़ा|भाडा|bhada|bhaada|गाड़ी\s*भाड़ा)",
    re.IGNORECASE,
)
TRANSPORT_CUES = re.compile(r"(transport|ट्रांसपोर्ट|भाड़ा|भाडा|bhada|bhaada)", re.IGNORECASE)
HAS_NUMBER = re.compile(r"(\d|सौ|हज़ार|हजार|sau|hazaar|hazar|बीस|तीस|चालीस|पचास|bees|tees|chalees|pachaas)")
MODE_CUES = (
    (re.compile(r"(नकद|नगद|nakad|naqad|nagad|cash|कैश)", re.IGNORECASE), "cash"),
    (re.compile(r"(upi|यूपीआई|gpay|phonepe|paytm)", re.IGNORECASE), "upi"),
    (re.compile(r"(bank|बैंक|neft|rtgs|cheque|चेक)", re.IGNORECASE), "bank"),
)


def _text_mode(text: str) -> str | None:
    for pattern, mode in MODE_CUES:
        if pattern.search(text):
            return mode
    return None


def routing_guard(scope: ToolScope, text: str, *, final: bool = False) -> str | None:
    """Server-side checks on the model's tool routing. Returns a fixed nudge for one retry, or (final=True)
    records a fixed notice so an intent the model missed is never silently lost."""
    proposals = scope.proposals
    live = [p for p in proposals if not p.get("superseded")]
    # Labour/transport payment misread as an arrival: reroute an existing farmer's crop-less, quantity-less
    # lot_intake to a cost payment.
    if COST_CUES.search(text):
        for p in live:
            f = p.get("fields") or {}
            if p["intent"] != "lot_intake" or not f.get("farmer_id") or f.get("crop") or f.get("quantity"):
                continue
            amount = (
                f.get("labour_flat_paise")
                or f.get("transport_paise")
                or ((f.get("advance_context") or {}).get("amount_paise"))
            )
            fields: dict[str, Any] = {
                "category": "transport" if TRANSPORT_CUES.search(text) else "labour",
                "note": "Paid for the farmer's lot (voice note)",
            }
            missing: list[str] = []
            if amount and int(amount) > 0:
                fields["amount_paise"] = str(amount)
            else:
                missing.append("amount")
            mode = _text_mode(text)
            if mode:
                fields["mode"] = mode
            else:
                missing.append("mode")
            p.clear()
            p.update(
                {
                    "intent": "cost_payment",
                    "status": "ready" if not missing else "incomplete",
                    "fields": fields,
                    "missing_fields": missing,
                    "ambiguities": {},
                    "problems": {},
                    "rerouted_from": "lot_intake",
                }
            )
        suspicious = [
            p
            for p in live
            if p["intent"] == "lot_intake"
            and not (p.get("fields") or {}).get("crop")
            and not (p.get("fields") or {}).get("quantity")
        ]
        has_cost = any(p["intent"] == "cost_payment" for p in live)
        if suspicious and has_cost:
            for p in suspicious:
                p["superseded"] = True
        elif suspicious and not final:
            return (
                "[server check] This note is a labour/transport (hamali/bhada) payment, not a new arrival. "
                "Call propose_cost_payment for it and do not propose an arrival."
            )
    # A new buyer registered but the sale in the same note was dropped.
    buyers = [p for p in live if p["intent"] == "party_create" and "buyer" in p["fields"].get("roles", [])]
    has_sale = any(p["intent"] == "sale" for p in live)
    if buyers and not has_sale and HAS_NUMBER.search(text) and SALE_CUES.search(text):
        name = buyers[0]["fields"].get("display_name", "")
        if not final:
            return (
                f"[server check] You registered buyer {name}; also call propose_sale for the sale in this note "
                f"(buyer_query={name})."
            )
        scope.proposals.append(
            {
                "intent": "notice",
                "status": "noted",
                "fields": {},
                "missing_fields": [],
                "ambiguities": {},
                "problems": {},
                "answer": f"Buyer {name} is ready. The sale wasn't understood; after confirming the buyer, "
                "please say the sale again.",
            }
        )
    return None


def _completeness(q: dict[str, Any]) -> tuple[int, int]:
    bound = q.get("depends_on") is not None or any((q.get("fields") or {}).get(f) for f in PARTY_FIELDS)
    return (len(q.get("problems") or {}), 0 if bound else 1)


def _collapse_identical(proposals: list[dict[str, Any]], *, allow_repeats: bool) -> None:
    """Identical proposals from one turn (same kind, party, crop, quantity, unit, lot, amounts) are one entry,
    whether each would become a draft, a parked row or a re-bound parked row. Genuinely repeated deliveries need
    explicit words ("do baar", "aur 40 crate"), which keep them separate."""
    if allow_repeats:
        return
    seen: dict[str, int] = {}
    for i, p in enumerate(proposals):
        if p.get("superseded") or p["intent"] in ("party_create", "party_match", "query", "transport_answer"):
            continue
        fields = {k: v for k, v in (p.get("fields") or {}).items() if k not in PARTY_FIELDS}
        identity = _party_identity(p, proposals)
        key = jsonb({"intent": p["intent"], "party": identity, "fields": fields})
        if key not in seen:
            seen[key] = i
            continue
        keep = seen[key]
        drop, keep = (keep, i) if _completeness(proposals[i]) < _completeness(proposals[keep]) else (i, keep)
        proposals[drop]["superseded"] = True
        seen[key] = keep


def _drop_retried(proposals: list[dict[str, Any]]) -> None:
    """The model may retry a call (tool calls can also run concurrently, so an early call may miss a party proposed
    in the same note). An unresolved proposal is dropped when an equivalent resolved one exists for the same
    mention, or for the same mention written in the other script (रमेश / Ramesh)."""

    def key(p: dict[str, Any]) -> tuple:
        f = p.get("fields") or {}
        return (
            p["intent"],
            f.get("quantity"),
            f.get("amount_paise"),
            f.get("crop"),
            f.get("lot_id"),
            p.get("party_role"),
        )

    def unresolved(p: dict[str, Any]) -> bool:
        return bool(p.get("party_role")) and set(p.get("problems") or {}) == {p["party_role"]}

    for i, p in enumerate(proposals):
        if p.get("superseded") or not p.get("party_mention") or not unresolved(p):
            continue
        mine = p["party_mention"]
        for j, q in enumerate(proposals):
            if j == i or q.get("superseded") or not q.get("party_mention") or unresolved(q) or key(q) != key(p):
                continue
            theirs = q["party_mention"]
            if normalize_text(mine) == normalize_text(theirs) or _is_devanagari(mine) != _is_devanagari(theirs):
                p["superseded"] = True
                break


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

    async def acquire_turn_lease(
        self, conversation_id: UUID, lease_seconds: float, wait_seconds: float | None = None
    ) -> None:
        """Serialise model turns per conversation with a durable lease taken in short transactions.

        Waits (polling, no connection held) while another job's lease is live; an expired lease from a crashed
        worker is taken over.
        """
        deadline = time.monotonic() + (wait_seconds if wait_seconds is not None else lease_seconds) + 5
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

    async def renew_turn_lease(self, conversation_id: UUID, lease_seconds: float) -> None:
        """Keep this turn's lease alive while the model and tools run; stops when cancelled."""
        while True:
            await asyncio.sleep(lease_seconds / 3)
            try:
                async with self.scope() as conn:
                    await execute(
                        conn,
                        "UPDATE conversation SET turn_lease_until = now() + make_interval(secs => :secs) "
                        "WHERE id = :id AND turn_lease_holder = :job",
                        {"id": conversation_id, "job": self.turn_holder, "secs": lease_seconds},
                    )
            except asyncio.CancelledError:
                raise
            except Exception:  # a missed renewal only shortens the lease; the turn itself continues
                log.warning("turn lease renewal failed for conversation %s", conversation_id)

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
        actor = self.actor(src)

        async def executor(index: int) -> dict[str, Any] | None:
            return await self._execute_proposal(actor, src, scope, index)

        scope.executor = executor
        snapshot = await build_snapshot(self.engine, actor, self.workspace_id, src["conversation_id"])
        turn = TurnInput(**{**turn.__dict__, "context": snapshot})
        # A live turn renews its lease, so waiting for one can take up to a full turn; a dead one expires quickly.
        await self.acquire_turn_lease(
            src["conversation_id"], TURN_LEASE_SECONDS, wait_seconds=self.settings.gemini_timeout_seconds + 30
        )
        renewer = asyncio.create_task(self.renew_turn_lease(src["conversation_id"], TURN_LEASE_SECONDS))
        try:
            # No transaction or connection is held while the model runs; tools open their own short ones.
            result = await providers.interpreter.interpret(turn, scope)
            nudge = routing_guard(scope, text)
            if nudge:
                # One fixed server nudge in the same turn when the model's routing misses an obvious intent.
                retry = TurnInput(**{**turn.__dict__, "text": nudge})
                second = await providers.interpreter.interpret(retry, scope)
                result.raw = {**result.raw, "nudge": nudge, "nudge_tool_calls": second.raw.get("tool_calls")}
                routing_guard(scope, text, final=True)
            allowed = allowed_numbers(snapshot, text, scope.results)
            committed = sum(1 for p in scope.proposals if (p.get("execution") or {}).get("recorded"))
            problems = validate_reply(result.reply_text, allowed, committed)
            model_reply: str | None = result.reply_text.strip() if not problems else None
            if problems and result.reply_text.strip():
                fix = TurnInput(
                    **{
                        **turn.__dict__,
                        "text": "[server check] Rewrite your last reply. Problems: "
                        + "; ".join(problems)
                        + ". Use only amounts from tool results; no minus signs; "
                        "do not call tools again unless something is still missing.",
                    }
                )
                again = await providers.interpreter.interpret(fix, scope)
                allowed = allowed_numbers(snapshot, text, scope.results)
                committed = sum(1 for p in scope.proposals if (p.get("execution") or {}).get("recorded"))
                if not validate_reply(again.reply_text, allowed, committed):
                    model_reply = again.reply_text.strip()
                result.raw = {**result.raw, "reply_problems": problems}
        finally:
            renewer.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await renewer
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
            "model_reply": model_reply,
        }
        return await self.advance(src, "interpreted", "processing", interpretation=interpretation)

    async def draft(self, src: dict[str, Any]) -> dict[str, Any]:
        interp = dict(src["interpretation"])
        proposals: list[dict[str, Any]] = interp["proposals"]
        active = [p for p in proposals if not p.get("superseded")]
        if len(active) > MAX_INSTRUCTIONS and not any(p.get("executed") for p in proposals):
            q = (
                f"This note has {len(active)} entries. Please split it into notes of at most "
                f"{MAX_INSTRUCTIONS} entries; nothing was recorded."
            )
            return await self._finish_clarification(src, {"question": q, "missing_fields": [], "reason": "too_many"})
        _drop_retried(proposals)
        _collapse_identical(proposals, allow_repeats=bool(REPEAT_WORDS.search(await self.turn_text(src))))
        drafted: dict[str, str] = dict(interp.get("drafted") or {})
        actions: dict[str, str] = dict(interp.get("actions") or {})
        notes: list[str] = list(interp.get("notes") or [])
        parked: list[dict[str, Any]] = list(interp.get("parked") or [])
        documents: list[dict[str, Any]] = list(interp.get("documents") or [])
        transport_lots: list[dict[str, Any]] = []
        questions: list[dict[str, Any]] = []
        actor = self.actor(src)
        order = sorted(range(len(proposals)), key=lambda i: proposals[i]["intent"] != "party_create")
        for i in order:
            p = proposals[i]
            if str(i) in drafted or p.get("superseded"):
                continue
            draft = None
            action = "ready"
            intent = p["intent"]
            execution = p.get("execution") or {}
            if p.get("executed"):
                draft = await drafts.get_draft(self.engine, actor, UUID(p["executed"]), self.workspace_id)
                action = {"patch": "updated", "cancel": "cancelled"}.get(intent, "ready")
                if execution.get("document"):
                    documents.append(execution["document"])
                if execution.get("patti"):
                    notes.append(execution["patti"])
            elif execution.get("note") or execution.get("document"):
                if execution.get("note"):
                    notes.append(execution["note"])
                if execution.get("document"):
                    documents.append(execution["document"])
                drafted[str(i)] = "noted"
                continue
            elif intent == "sale":
                party = self._new_buyer_draft(p, proposals, drafted)
                if party is not None:
                    question = await self._defer_sale(src, p, party)
                    drafted[str(i)] = "deferred"
                    interp["drafted"] = drafted
                    if "note" in question:
                        notes.append(question["note"])
                        parked.append(
                            {"kind": "sale", "summary": question["note"], "waiting_for_draft_id": party["draft_id"]}
                        )
                    else:
                        questions.append(question)
                    continue
                draft, question = await self._sale(actor, p)
                if question:
                    questions.append(question)
            elif intent == "party_create" and p["status"] == "ready":
                draft = await self._create(actor, "party_create", p["fields"], questions)
            elif intent in ("patch", "cancel"):
                draft, question = await self._patch_or_cancel(actor, p)
                action = "updated" if intent == "patch" else "cancelled"
                if question:
                    questions.append(question)
            elif intent == "party_match":
                notes.append(f"{p['matched']['name']} already exists ({p['matched']['ref']}); using that record.")
                drafted[str(i)] = "noted"
            elif intent == "undo":
                note, question, undo_draft = await self._undo_last(actor, src)
                if undo_draft is not None:
                    draft = undo_draft
                if note:
                    notes.append(note)
                    if undo_draft is None:
                        drafted[str(i)] = "noted"
                if question:
                    questions.append(question)
            elif intent in ("query", "notice"):
                notes.append(p["answer"])
                drafted[str(i)] = "noted"
            elif intent == "statement":
                settlement = await self._settle_for_patti(actor, src, p)
                if settlement is not None:
                    draft = settlement
                    notes.append(
                        "The patti will be issued right after the settlement is recorded."
                        if self.settings.voice_auto_record
                        else "The patti will be issued automatically after you confirm the settlement."
                    )
                    note, question, doc = None, None, None
                else:
                    try:
                        note, question, doc = await self._statement(actor, p)
                    except Exception:
                        log.exception("statement rendering failed")
                        note, question, doc = (
                            None,
                            {
                                "question": "The patti could not be generated right now; please ask again in a moment.",
                                "missing_fields": [],
                                "server_text": True,
                            },
                            None,
                        )
                if note:
                    notes.append(note)
                    drafted[str(i)] = "noted"
                if doc:
                    documents.append(doc)
                if question:
                    questions.append(question)
            elif intent == "transport_answer":
                patched, note, question = await self._apply_transport(actor, src, p)
                for d in patched:
                    actions[d["id"]] = "updated"
                    src = await self._record_draft(src, {**interp, "actions": actions}, d)
                    if d.get("status") == "blocked":
                        missing = (d.get("preview") or {}).get("missing_fields") or []
                        questions.append({**self._missing_question(missing), "server_text": True})
                if patched:
                    drafted[str(i)] = "noted"
                    interp["patched"] = [*interp.get("patched", []), *[d["id"] for d in patched]]
                if note:
                    notes.append(note)
                    drafted[str(i)] = "noted"
                if question:
                    questions.append(question)
            elif intent in DRAFT_HANDLERS:
                role = p.get("party_role")
                if (
                    p.get("depends_on") is None
                    and role
                    and set(p.get("problems") or {}) == {role}
                    and not p.get("ambiguities")
                ):
                    idx = new_party_index(proposals, p.get("party_mention"), role)
                    if idx is not None:
                        p = {**p, "depends_on": idx, "problems": {}}
                if p.get("depends_on") is not None and not (p.get("ambiguities") or p.get("problems")):
                    note = await self._defer_generic(src, p, proposals, drafted)
                    if note:
                        name = proposals[p["depends_on"]]["fields"].get("display_name")
                        parked.append(
                            {"kind": intent, "summary": note, "waiting_for_draft_id": drafted.get(str(p["depends_on"]))}
                        )
                        if (
                            intent == "lot_intake"
                            and "transport_paise" not in p["fields"]
                            and (await self._transport_required())
                        ):
                            transport_lots.append({"ref": None, "farmer": name, "parked": True})
                        notes.append(note)
                        drafted[str(i)] = "deferred"
                        interp["drafted"] = drafted
                        continue
                if p["status"] != "ready":
                    questions.append(self._proposal_question(p))
                else:
                    draft = await self._create(actor, intent, p["fields"], questions)
            if draft is not None:
                drafted[str(i)] = draft["id"]
                actions[draft["id"]] = action
                if draft.get("status") == "blocked":
                    missing = (draft.get("preview") or {}).get("missing_fields") or []
                    if draft["kind"] in ("lot_intake", "lot_arrival") and missing == ["transport_paise"]:
                        transport_lots.append({"ref": draft["id"], "farmer": _farmer_name(draft)})
                    else:
                        questions.append({**self._missing_question(missing), "server_text": True})
            interp["drafted"] = drafted
            interp["actions"] = actions
            interp["notes"] = notes
            interp["parked"] = parked
            interp["documents"] = documents
            if draft is not None:
                src = await self._record_draft(src, interp, draft)
        real_drafts = list(
            dict.fromkeys(
                [*(d for d in drafted.values() if d not in ("deferred", "noted")), *interp.get("patched", [])]
            )
        )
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
        if transport_lots:
            names = ", ".join(t["farmer"] for t in transport_lots if t["farmer"]) or "these"
            questions.append(
                {
                    "question": f"Transport charge for {names} lot{'s' if len(transport_lots) > 1 else ''}? "
                    "(₹ each, or say 0)",
                    "missing_fields": ["transport_paise"],
                    "candidates": {"transport_lots": transport_lots},
                    "server_text": True,
                }
            )
        prefix = ""
        recorded: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
        if real_drafts:
            loaded = await self._load_drafts(actor, real_drafts)
            still_open = loaded
            if self.settings.voice_auto_record:
                still_open = []
                for d in loaded:
                    res = await auto_confirm(self.engine, actor, self.workspace_id, UUID(d["id"]))
                    if res.recorded:
                        recorded.append((res.draft, res.receipt))
                    else:
                        still_open.append(res.draft)
                        if res.reason in ("preview_changed", "stale_revision", "day_closed", "insufficient_stock"):
                            questions.append(
                                {
                                    "question": f"{_draft_line_safe(res.draft)} could not be recorded "
                                    f"({res.reason.replace('_', ' ')}); please check and say it again.",
                                    "missing_fields": [],
                                    "server_text": True,
                                }
                            )
                        elif res.reason == "needs_explicit_confirmation":
                            notes.append(
                                f"{_draft_line_safe(res.draft)}: tap Confirm to apply it (it cannot be undone)."
                            )
            prefix = " ".join(
                t
                for t in (
                    recorded_text(recorded),
                    turn_reply_text([(actions.get(d["id"], "ready"), d) for d in still_open]) if still_open else "",
                )
                if t
            )
        notes_text = " ".join(notes)
        notes_text = " ".join(notes)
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
            if not all(q.get("server_text") for q in questions):
                merged["question"] = guard_question(merged["question"], fallback)
            lead = " ".join(t for t in (recorded_text(recorded), notes_text) if t)
            if lead:
                merged["question"] = f"{lead} {merged['question']}"
            if interp.get("model_reply"):
                merged["server_question"] = merged["question"]
                merged["question"] = interp["model_reply"]
            return await self._finish_clarification(src, merged, interp)
        if not real_drafts and not notes and interp.get("model_reply"):
            text = interp["model_reply"]
            if interp.get("clarifications") or asks_user(text):
                known = [
                    f
                    for c in interp.get("clarifications") or []
                    for f in c.get("missing_fields", [])
                    if f in FIELD_LABELS
                ]
                return await self._finish_clarification(
                    src, {"question": text, "missing_fields": known, "reason": "model_question"}, interp
                )
            await self.event(src, "assistant", {"text": text, "generated": "model_validated"}, "assistant")
            interp["assistant_text"] = text
            return await self.advance(src, "answered", "answered", interpretation=interp)
        if not real_drafts and not notes:
            q = "I could not find an entry in this note. Please say it again."
            return await self._finish_clarification(src, {"question": q, "missing_fields": [], "reason": "no_intent"})
        text = " ".join(t for t in (prefix, notes_text) if t)
        generated = "server"
        if interp.get("model_reply"):
            interp["server_text"] = text
            text, generated = interp["model_reply"], "model_validated"
        await self.event(src, "assistant", {"text": text, "generated": generated}, "assistant")
        interp["assistant_text"] = text
        if not real_drafts and not any(d == "deferred" for d in drafted.values()):
            return await self.advance(src, "answered", "answered", interpretation=interp)
        state = "recorded" if recorded and len(recorded) == len(real_drafts) else "awaiting_confirmation"
        return await self.advance(src, "drafted", state, interpretation=interp)

    async def _undo_last(
        self, actor: Actor, src: dict[str, Any]
    ) -> tuple[str | None, dict[str, Any] | None, dict[str, Any] | None]:
        """Reverse the most recent recorded entry of this conversation with an auto-confirmed amendment."""
        async with self.scope() as conn:
            row = await fetch_one(
                conn,
                """
                SELECT r.id, r.short_ref, d.id AS draft_id FROM draft d
                JOIN confirmation_receipt r ON r.draft_id = d.id
                WHERE d.created_by = :uid AND d.status = 'committed' AND d.kind NOT IN ('amendment', 'party_merge',
                      'day_close')
                  AND d.id IN (SELECT unnest(s.draft_ids) FROM source_message s WHERE s.conversation_id = :conv)
                  AND NOT EXISTS (SELECT 1 FROM draft a WHERE a.kind = 'amendment' AND a.status = 'committed'
                                  AND a.payload->>'target_id' = CAST(r.id AS text))
                ORDER BY r.created_at DESC LIMIT 1
                """,
                {"uid": self.user_id, "conv": src["conversation_id"]},
            )
        if row is None:
            return (
                None,
                {
                    "question": "There is no recorded entry to undo in this conversation.",
                    "missing_fields": [],
                    "server_text": True,
                },
                None,
            )
        original = await drafts.get_draft(self.engine, actor, row["draft_id"], self.workspace_id)
        try:
            res = await reverse_receipt(self.engine, actor, self.workspace_id, row["id"], "Undo requested by voice")
        except AppError as exc:
            if exc.status == 403:
                return (
                    None,
                    {
                        "question": "You don't have permission to undo recorded entries. Ask the owner.",
                        "missing_fields": [],
                        "server_text": True,
                    },
                    None,
                )
            return (
                None,
                {
                    "question": f"{_draft_line_safe(original)} cannot be undone by voice ({exc.message})",
                    "missing_fields": [],
                    "server_text": True,
                },
                None,
            )
        if not res.recorded:
            return (
                None,
                {
                    "question": f"Undo of {row['short_ref']} needs a check: please say it again.",
                    "missing_fields": [],
                    "server_text": True,
                },
                None,
            )
        return (
            f"Undone: {_draft_line_safe(original)} ({row['short_ref']}). The original is kept with a reversal, "
            f"receipt {res.receipt['short_ref'] if res.receipt else ''}.",
            None,
            res.draft,
        )

    def _proposal_question(self, p: dict[str, Any]) -> dict[str, Any]:
        ambiguities = p.get("ambiguities") or {}
        if ambiguities:
            names = "; ".join(
                f"{k}: " + ", ".join(f"{c.get('name') or c.get('farmer')} ({c['ref']})" for c in v)
                for k, v in ambiguities.items()
            )
            return {
                "question": f"Which one do you mean? {names}",
                "missing_fields": sorted(ambiguities),
                "candidates": ambiguities,
                "server_text": True,
            }
        if p.get("problems"):
            return {
                "question": " ".join(p["problems"].values()),
                "missing_fields": sorted(p["problems"]),
                "server_text": True,
            }
        return {**self._missing_question(p.get("missing_fields") or []), "server_text": True}

    async def _settle_for_patti(self, actor: Actor, src: dict[str, Any], p: dict[str, Any]) -> dict[str, Any] | None:
        """'Patti banao' on an unsettled lot/farmer-day means settle it: create the settlement draft and issue the
        patti only after its confirmed receipt. Returns None when there is nothing to settle (already settled)."""
        fields = p.get("fields") or {}
        if p["status"] != "ready" or fields.get("type") not in ("lot_patti", "farmer_daily_patti"):
            return None
        if fields["type"] == "lot_patti":
            raw = {"subject": "lot", "lot_id": fields["subject_id"]}
        else:
            raw = {"subject": "farmer_day", "farmer_id": fields["subject_id"]}
        try:
            orphan = await self._orphan_draft("settlement", raw)
            draft = (
                await drafts.get_draft(self.engine, actor, orphan, self.workspace_id)
                if orphan
                else await drafts.create_draft(self.engine, actor, self.workspace_id, "settlement", raw)
            )
        except AppError:
            return None
        async with self.scope() as conn:
            exists = await fetch_one(
                conn,
                "SELECT 1 AS ok FROM voice_pending_document WHERE settlement_draft_id = :d AND state = 'waiting'",
                {"d": UUID(draft["id"])},
            )
            if exists is None:
                await execute(
                    conn,
                    """
                    INSERT INTO voice_pending_document (workspace_id, id, actor_user_id, conversation_id,
                                                        source_message_id, settlement_draft_id, request)
                    VALUES (:ws, :id, :uid, :conv, :src, :d, CAST(:req AS jsonb))
                    """,
                    {
                        "ws": self.workspace_id,
                        "id": uuid.uuid4(),
                        "uid": self.user_id,
                        "conv": src["conversation_id"],
                        "src": self.source_id,
                        "d": UUID(draft["id"]),
                        "req": jsonb(fields),
                    },
                )
        return draft

    async def _statement(
        self, actor: Actor, p: dict[str, Any]
    ) -> tuple[str | None, dict[str, Any] | None, dict[str, Any] | None]:
        if p["status"] != "ready":
            return None, self._proposal_question(p), None
        from app.artifacts import build_artifact_store
        from app.documents import service as documents

        try:
            doc, _ = await documents.issue_statement(
                self.engine, build_artifact_store(self.settings), actor, self.workspace_id, p["fields"]
            )
        except AppError as exc:
            return None, {"question": exc.message, "missing_fields": [], "server_text": True}, None
        label = {
            "lot_patti": "Lot patti",
            "farmer_daily_patti": "Farmer daily patti",
            "buyer_statement": "Buyer statement",
        }.get(doc["type"], "Statement")
        brief = {k: doc.get(k) for k in ("id", "serial", "type", "revision", "language")}
        return (f"{label} ready: {doc['serial']} (revision {doc['revision']}). No money was posted.", None, brief)

    async def _transport_required(self) -> bool:
        if not hasattr(self, "_transport_req"):
            async with self.scope() as conn:
                row = await fetch_one(conn, "SELECT charges FROM workspace WHERE id = :id", {"id": self.workspace_id})
            self._transport_req = bool(row) and (row["charges"].get("transport") or {}).get("basis") == (
                "per_lot_confirmed"
            )
        return self._transport_req

    async def _apply_transport(
        self, actor: Actor, src: dict[str, Any], p: dict[str, Any]
    ) -> tuple[list[dict[str, Any]], str | None, dict[str, Any] | None]:
        """Apply one spoken transport answer to every blocked lot draft in this conversation (and to arrivals still
        parked for a new farmer). Per-farmer amounts win; the rest get the 'others/all' amount."""
        if p["status"] != "ready":
            return [], None, self._proposal_question(p)
        answer = p["fields"]
        scope = ToolScope(self.engine, actor, self.workspace_id, conversation_id=src["conversation_id"])
        open_drafts = await scope._open_drafts()
        targets = [
            d
            for d in open_drafts
            if d["kind"] in ("lot_intake", "lot_arrival")
            and d["status"] == "blocked"
            and "transport_paise" in ((d["preview"] or {}).get("missing_fields") or [])
        ]

        def amount_for(name: str) -> str | None:
            norm = normalize_text(name)
            for a in answer["assignments"]:
                want = normalize_text(a["farmer"])
                if want and norm and (want == norm or want in norm or norm in want):
                    return a["paise"]
            return answer["others"]

        patched: list[dict[str, Any]] = []
        for d in targets:
            paise = amount_for(((d["preview"] or {}).get("farmer") or {}).get("display_name") or "")
            if paise is None:
                continue
            try:
                patched.append(
                    await drafts.patch_draft(
                        self.engine,
                        actor,
                        d["id"],
                        self.workspace_id,
                        {"expected_revision": d["revision"], "patch": {"transport_paise": paise}},
                    )
                )
            except AppError as exc:
                if exc.status == 403:
                    raise
        async with self.scope() as conn:
            waiting = await fetch_all(
                conn,
                "SELECT v.id, v.sale_fields, pd.payload->>'display_name' AS name FROM voice_pending_sale v "
                "JOIN draft pd ON pd.id = v.party_draft_id WHERE v.conversation_id = :conv AND v.state = 'waiting' "
                "AND v.draft_kind = 'lot_intake' AND NOT (v.sale_fields ? 'transport_paise')",
                {"conv": src["conversation_id"]},
            )
            updated = 0
            for w in waiting:
                paise = amount_for(w["name"] or "")
                if paise is None:
                    continue
                await execute(
                    conn,
                    "UPDATE voice_pending_sale SET sale_fields = sale_fields || jsonb_build_object('transport_paise', "
                    "CAST(:p AS text)), updated_at = now() WHERE id = :id",
                    {"p": paise, "id": w["id"]},
                )
                updated += 1
        if not patched and not updated:
            return (
                [],
                None,
                {
                    "question": "There is no lot waiting for a transport charge.",
                    "missing_fields": [],
                    "server_text": True,
                },
            )
        note = f"Transport charge noted for {updated} lot(s) waiting for a new farmer." if updated else None
        return patched, note, None

    async def _defer_generic(
        self, src: dict[str, Any], p: dict[str, Any], proposals: list[dict[str, Any]], drafted: dict[str, str]
    ) -> str | None:
        """Park a proposal that names a farmer/buyer proposed in this same note until that party is confirmed."""
        idx = p["depends_on"]
        party_draft = drafted.get(str(idx))
        if not party_draft or party_draft in ("deferred", "noted"):
            return None
        party = proposals[idx]["fields"]
        role = "farmer" if p.get("party_field") == "farmer_id" else "buyer"
        fields = {k: v for k, v in p["fields"].items() if k != p["party_field"]}
        async with self.scope() as conn:
            await execute(
                conn,
                """
                INSERT INTO voice_pending_sale (workspace_id, id, actor_user_id, conversation_id, source_message_id,
                                                party_draft_id, party_role, sale_fields, draft_kind, party_field)
                VALUES (:ws, :id, :uid, :conv, :src, :party, :role, CAST(:fields AS jsonb), :kind, :pf)
                """,
                {
                    "ws": self.workspace_id,
                    "id": uuid.uuid4(),
                    "uid": self.user_id,
                    "conv": src["conversation_id"],
                    "src": self.source_id,
                    "party": UUID(party_draft),
                    "role": role,
                    "fields": jsonb(fields),
                    "kind": p["intent"],
                    "pf": p["party_field"],
                },
            )
        what = describe_proposal(p["intent"], {**fields, "party_name": party.get("display_name")})
        name = party.get("display_name")
        if self.settings.voice_auto_record:
            return f"{what} will be recorded as soon as the new {role} {name} is saved."
        return f"After you confirm the new {role} {name}, this draft is created automatically: {what}."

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
        if self.settings.voice_auto_record:
            return {"note": f"The sale will be recorded as soon as the new buyer {party['display_name']} is saved."}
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

    async def _link_draft(self, src: dict[str, Any], draft: dict[str, Any]) -> None:
        async with self.scope() as conn:
            await execute(
                conn,
                "UPDATE source_message SET draft_ids = CASE WHEN CAST(:d AS uuid) = ANY(draft_ids) THEN draft_ids "
                "ELSE array_append(draft_ids, CAST(:d AS uuid)) END, updated_at = now() WHERE id = :id",
                {"d": draft["id"], "id": self.source_id},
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

    async def _linked_same(self, kind: str, raw: dict[str, Any], occurrence: int = 0) -> UUID | None:
        """A draft from an earlier attempt of THIS note with the same canonical payload (crash-retry safety)."""
        try:
            payload = DRAFT_HANDLERS[kind].normalize(raw)
        except AppError:
            return None
        async with self.scope() as conn:
            row = await fetch_one(
                conn,
                "SELECT d.id FROM draft d JOIN source_message s ON d.id = ANY(s.draft_ids) WHERE s.id = :src "
                "AND d.kind = :kind AND d.payload = CAST(:p AS jsonb) ORDER BY d.created_at OFFSET :n LIMIT 1",
                {"src": self.source_id, "kind": kind, "p": jsonb(payload), "n": occurrence},
            )
        return row["id"] if row else None

    async def _execute_proposal(
        self, actor: Actor, src: dict[str, Any], scope: ToolScope, index: int
    ) -> dict[str, Any] | None:
        """D42: carry out one complete proposal inside the tool call (draft, then auto-record under D41) and return
        the real outcome to the model. Incomplete/ambiguous proposals are left for a question."""
        p = scope.proposals[index]
        intent = p["intent"]
        if p.get("status") != "ready" or p.get("depends_on") is not None:
            return None
        if intent == "day_close":
            return None  # drafted after the turn, when this note no longer counts as an in-flight message
        executed = sum(1 for q in scope.proposals if q.get("executed"))
        if executed >= MAX_INSTRUCTIONS:
            p["status"] = "incomplete"
            p["problems"] = {"limit": f"At most {MAX_INSTRUCTIONS} entries per note; send the rest in a new note."}
            return {"recorded": False, "problem": p["problems"]["limit"]}
        occurrence = sum(
            1
            for q in scope.proposals[:index]
            if q.get("executed") and q["intent"] == intent and q.get("fields") == p.get("fields")
        )
        questions: list[dict[str, Any]] = []
        draft: dict[str, Any] | None = None
        if intent == "statement":
            settlement = await self._settle_for_patti(actor, src, p)
            if settlement is not None:
                await self._link_draft(src, settlement)
                draft = settlement
            else:
                note, question, doc = await self._statement(actor, p)
                return {"note": note, "document": doc, "problem": (question or {}).get("question")}
        elif intent == "sale":
            raw = {k: p["fields"][k] for k in SALE_FIELDS if k in p["fields"]}
            raw["source_message_id"] = str(self.source_id)
            same = await self._linked_same("sale", raw, occurrence)
            if same:
                draft = await drafts.get_draft(self.engine, actor, same, self.workspace_id)
            else:
                draft, question = await self._sale(actor, p)
                if question and draft is None:
                    return {"recorded": False, "problem": question["question"]}
        elif intent in ("patch", "cancel"):
            draft, question = await self._patch_or_cancel(actor, p)
            if draft is None:
                return {"recorded": False, "problem": (question or {}).get("question")}
        elif intent in DRAFT_HANDLERS:
            same = await self._linked_same(intent, p["fields"], occurrence)
            if same:
                draft = await drafts.get_draft(self.engine, actor, same, self.workspace_id)
            else:
                draft = await self._create(actor, intent, p["fields"], questions)
            if draft is None:
                problem = questions[0]["question"] if questions else None
                if intent == "amendment" and p["fields"].get("target_kind") in ("lot_intake", "lot_arrival"):
                    problem = await self._arrival_correction_problem(p) or problem
                if problem:
                    # handled: the draft stage turns this into the question instead of retrying the same draft
                    p["status"] = "incomplete"
                    p["problems"] = {"record": problem}
                return {"recorded": False, "problem": problem}
        else:
            return None
        await self._link_draft(src, draft)
        p["executed"] = draft["id"]
        receipt = None
        if self.settings.voice_auto_record:
            res = await auto_confirm(self.engine, actor, self.workspace_id, UUID(draft["id"]))
            draft, receipt = res.draft, res.receipt
        out = execution_result(draft, receipt)
        if intent == "statement" and receipt is not None:
            try:
                note, _question, doc = await self._statement(actor, p)
            except Exception:  # rendering problem: the waiting patti row is issued later by voice_issue_document
                log.exception("patti issue after settlement failed; left for the document job")
                out["patti"] = "The settlement is recorded; the patti will be issued shortly."
                return out
            async with self.scope() as conn:
                await execute(
                    conn,
                    "UPDATE voice_pending_document SET state = 'issued', updated_at = now(), "
                    "document_id = :doc WHERE settlement_draft_id = :d AND state = 'waiting'",
                    {"doc": UUID(doc["id"]) if doc else None, "d": UUID(draft["id"])},
                )
            out.update({"patti": note, "document": doc})
        elif intent == "statement":
            out["patti"] = (
                "The patti will be issued right after the settlement is recorded."
                if self.settings.voice_auto_record
                else "The patti will be issued automatically after you confirm the settlement."
            )
        return out

    async def _arrival_correction_problem(self, p: dict[str, Any]) -> str | None:
        """Plain explanation when an arrival correction is refused because the lot already has sales."""
        async with self.scope() as conn:
            row = await fetch_one(
                conn,
                f"""
                SELECT l.short_ref, l.unit, coalesce(sum(s.quantity), 0) AS sold
                FROM confirmation_receipt r
                JOIN lot l ON l.id = CAST(r.result->'lot'->>'id' AS uuid)
                LEFT JOIN sale s ON s.lot_id = l.id AND {live("s")}
                WHERE r.id = CAST(:rid AS uuid) GROUP BY l.short_ref, l.unit
                """,
                {"rid": p["fields"].get("target_id")},
            )
        if row is None or not row["sold"]:
            return None
        sold = format(Decimal(row["sold"]).normalize(), "f")
        wanted = (p["fields"].get("replacement") or {}).get("quantity")
        if wanted is not None and Decimal(str(wanted)) < Decimal(row["sold"]):
            return (
                f"{sold} {row['unit']} already bik chuke hain lot {row['short_ref']} se, isliye aamad {wanted} "
                f"{row['unit']} nahi ho sakti. Sahi quantity batayein."
            )
        return (
            f"Lot {row['short_ref']} se {sold} {row['unit']} already bik chuke hain, isliye aamad seedhe badli "
            "nahi ja sakti. Extra maal ho to 'is lot mein aur maal aaya' bolein."
        )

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
            if exc.status == 403:
                who = (
                    "Only the owner can close the day."
                    if kind == "day_close"
                    else ("You don't have permission to record this. Ask the owner.")
                )
                questions.append({"question": who, "missing_fields": [], "server_text": True})
                return None
            if exc.status == 404:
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
        """Fixed templates only; a raw field name never reaches the user."""
        sentences = [MISSING_SENTENCES[m] for m in missing if m in MISSING_SENTENCES]
        asks = [FIELD_LABELS.get(m) or _humanize(m) for m in missing if m not in MISSING_SENTENCES]
        parts = [*sentences]
        if asks:
            parts.append(f"Please tell me the {', '.join(asks)}.")
        return {"question": " ".join(parts) or NEUTRAL_QUESTION, "missing_fields": missing}

    async def _finish_clarification(
        self, src: dict[str, Any], clarification: dict[str, Any], interp: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        extra = {"interpretation": interp} if interp is not None else {}
        src = await self.advance(src, "clarification", "clarification", clarification=clarification, **extra)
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
            _ensure_turn_listener(engine)
            token = _TURN_SOURCE.set(str(turn.source_id))
            try:
                await turn.draft(src)
            finally:
                _TURN_SOURCE.reset(token)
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


ENGINE_JOB_HANDLERS = {
    "voice_turn": process_voice_job,
    "voice_resume": resume_pending_sales,
    "voice_issue_document": issue_pending_documents,
}
