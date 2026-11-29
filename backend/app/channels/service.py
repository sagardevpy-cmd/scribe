"""WhatsApp intake, linking and routing. Reuses the shared draft controller and the voice/text intake pipeline."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
import uuid
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.channels import whatsapp as wa
from app.config import Settings, get_settings
from app.db import execute, fetch_all, fetch_one, jsonb, set_local, set_scope
from app.domain import drafts
from app.domain.values import iso_z, utcnow
from app.errors import AppError, not_found
from app.identity import Actor, token_hash
from app.sms import mask_phone

log = logging.getLogger("app.channels")

LINK_TTL = timedelta(minutes=10)
LINK_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
LINK_RE = re.compile(r"^\s*LINK\s+([A-Z0-9]{4}-?[A-Z0-9]{4})\s*$", re.IGNORECASE)
NO_SESSION = UUID(int=0)

ONBOARDING_TEXT = (
    "Namaste! This is TradeScribe. This number is not linked to a TradeScribe account. "
    "Sign in on the TradeScribe website with your phone, open Settings > WhatsApp and send the LINK code shown there."
)


async def ingress_scope(conn: AsyncConnection) -> None:
    """Narrow pre-scope path for channel ingress/outbound tables only (see whatsapp_*_scope policies)."""
    await set_scope(conn, workspace_id=None, user_id=None)
    await set_local(conn, "app.channel_ingress", "on")


def _norm_code(code: str) -> str:
    return code.upper().replace("-", "")


# ---------- link challenges (web side) ----------


async def create_link_challenge(engine: AsyncEngine, settings: Settings, actor: Actor) -> dict[str, Any]:
    if actor.is_sample:
        raise AppError(403, "forbidden", "Sample sessions cannot link WhatsApp.")
    if not settings.whatsapp_inbound_configured:
        raise AppError(503, "whatsapp_not_configured", "WhatsApp is not set up for this service yet.")
    raw = "".join(secrets.choice(LINK_ALPHABET) for _ in range(8))
    code = f"{raw[:4]}-{raw[4:]}"
    expires = utcnow() + LINK_TTL
    challenge_id = uuid.uuid4()
    async with engine.begin() as conn:
        await set_scope(conn, workspace_id=None, user_id=actor.user_id)
        # A new challenge invalidates the user's earlier unconsumed ones.
        await execute(
            conn,
            "UPDATE link_challenge SET expires_at = least(expires_at, now()) WHERE user_id = :uid "
            "AND consumed_at IS NULL",
            {"uid": actor.user_id},
        )
        await execute(
            conn,
            "INSERT INTO link_challenge (id, user_id, code_digest, expires_at) VALUES (:id, :uid, :d, :exp)",
            {"id": challenge_id, "uid": actor.user_id, "d": token_hash(_norm_code(code)), "exp": expires},
        )
    return {
        "challenge_id": str(challenge_id),
        "code": f"LINK {code}",
        "expires_at": iso_z(expires),
        "whatsapp_number": settings.whatsapp_display_number or None,
        "channel_configured": settings.whatsapp_inbound_configured,
        "instructions": "Send this exact message from your WhatsApp to the TradeScribe number within 10 minutes.",
    }


async def list_channel_identities(engine: AsyncEngine, actor: Actor) -> dict[str, Any]:
    async with engine.begin() as conn:
        await set_scope(conn, workspace_id=None, user_id=actor.user_id)
        rows = await fetch_all(
            conn,
            "SELECT provider, provider_contact_id, verified_at FROM channel_identity WHERE user_id = :uid "
            "ORDER BY verified_at",
            {"uid": actor.user_id},
        )
    return {
        "items": [
            {
                "channel": "phone" if r["provider"] == "phone_otp" else r["provider"],
                "phone_masked": mask_phone(
                    r["provider_contact_id"] if r["provider"] == "phone_otp" else "+" + r["provider_contact_id"]
                ),
                "linked_at": iso_z(r["verified_at"]),
            }
            for r in rows
        ]
    }


async def unlink_whatsapp(engine: AsyncEngine, actor: Actor) -> dict[str, Any]:
    async with engine.begin() as conn:
        await set_scope(conn, workspace_id=None, user_id=actor.user_id)
        rows = await fetch_all(
            conn,
            "SELECT provider_contact_id FROM channel_identity WHERE user_id = :uid AND provider = 'whatsapp'",
            {"uid": actor.user_id},
        )
        for r in rows:
            # channel_identity has no DELETE grant; detach by moving the identity to a tombstone contact id.
            await execute(
                conn,
                "UPDATE channel_identity SET provider_contact_id = :tomb WHERE user_id = :uid "
                "AND provider = 'whatsapp' AND provider_contact_id = :c",
                {"tomb": f"unlinked:{uuid.uuid4()}", "uid": actor.user_id, "c": r["provider_contact_id"]},
            )
            await execute(
                conn,
                "UPDATE whatsapp_contact SET user_id = NULL, active_workspace_id = NULL, updated_at = now() "
                "WHERE wa_id = :w",
                {"w": r["provider_contact_id"]},
            )
    return {"unlinked": len(rows)}


# ---------- webhook intake ----------


async def receive_webhook(engine: AsyncEngine, settings: Settings, raw: bytes) -> dict[str, Any]:
    """Persist the verified raw delivery and its processing job durably before the caller ACKs."""
    digest = hashlib.sha256(raw).hexdigest()
    delivery_id = uuid.uuid4()
    async with engine.begin() as conn:
        await ingress_scope(conn)
        row = await fetch_one(
            conn,
            "INSERT INTO whatsapp_webhook_delivery (id, body_sha256, body) VALUES (:id, :h, :b) "
            "ON CONFLICT (body_sha256) DO NOTHING RETURNING id",
            {"id": delivery_id, "h": digest, "b": raw.decode("utf-8")},
        )
        if row is None:
            return {"duplicate": True}
        await set_local(conn, "app.job_dispatch", "on")
        await execute(
            conn,
            "INSERT INTO job (id, workspace_id, kind, payload, idempotency_key) "
            "VALUES (:id, NULL, 'whatsapp_webhook', CAST(:p AS jsonb), :k)",
            {"id": uuid.uuid4(), "p": jsonb({"delivery_id": str(delivery_id)}), "k": f"wa_delivery:{delivery_id}"},
        )
    return {"duplicate": False, "delivery_id": str(delivery_id)}


async def enqueue_outbound(
    conn: AsyncConnection,
    *,
    logical_key: str,
    to_wa_id: str,
    message_type: str,
    body: dict[str, Any],
    workspace_id: UUID | None = None,
) -> None:
    out_id = uuid.uuid4()
    row = await fetch_one(
        conn,
        """
        INSERT INTO whatsapp_outbound (id, workspace_id, logical_key, to_wa_id, message_type, body)
        VALUES (:id, :ws, :lk, :to, :t, CAST(:b AS jsonb)) ON CONFLICT (logical_key) DO NOTHING RETURNING id
        """,
        {"id": out_id, "ws": workspace_id, "lk": logical_key, "to": to_wa_id, "t": message_type, "b": jsonb(body)},
    )
    if row is None:
        return
    await set_local(conn, "app.job_dispatch", "on")
    await execute(
        conn,
        "INSERT INTO job (id, workspace_id, kind, payload, idempotency_key) "
        "VALUES (:id, NULL, 'whatsapp_send', CAST(:p AS jsonb), :k)",
        {"id": uuid.uuid4(), "p": jsonb({"outbound_id": str(out_id)}), "k": f"wa_send:{out_id}"},
    )
    await set_local(conn, "app.job_dispatch", "")


async def _reply_text(
    conn: AsyncConnection, msg: wa.InboundMessage, suffix: str, text: str, workspace_id: UUID | None = None
) -> None:
    await enqueue_outbound(
        conn,
        logical_key=f"reply:{msg.provider_message_id}:{suffix}",
        to_wa_id=msg.wa_id,
        message_type="text",
        body={"text": text[:4000]},
        workspace_id=workspace_id,
    )


def draft_preview_message(draft: dict[str, Any]) -> dict[str, Any]:
    """Interactive preview whose buttons resolve to the same confirm fields as the web."""
    preview = draft.get("preview") or {}
    lines = [preview.get("summary") or draft["kind"], *preview.get("effects", [])[:5]]
    buttons = []
    if draft.get("can_confirm"):
        buttons.append(
            {"id": wa.confirm_button_id(draft["id"], draft["revision"], draft["preview_hash"]), "title": "Confirm"}
        )
    buttons.append({"id": wa.cancel_button_id(draft["id"]), "title": "Cancel"})
    return {"text": "\n".join(str(x) for x in lines)[:1000], "buttons": buttons}


async def send_draft_preview(engine: AsyncEngine, user_id: UUID, draft: dict[str, Any]) -> bool:
    """Queue a WhatsApp preview of a draft for its creator when they have a linked number."""
    async with engine.begin() as conn:
        await set_scope(conn, workspace_id=None, user_id=user_id)
        ident = await fetch_one(
            conn,
            "SELECT provider_contact_id FROM channel_identity WHERE user_id = :uid AND provider = 'whatsapp' "
            "AND provider_contact_id NOT LIKE 'unlinked:%'",
            {"uid": user_id},
        )
        if ident is None:
            return False
        await set_local(conn, "app.channel_ingress", "on")
        await enqueue_outbound(
            conn,
            logical_key=f"preview:{draft['id']}:{draft['revision']}",
            to_wa_id=ident["provider_contact_id"],
            message_type="interactive",
            body=draft_preview_message(draft),
            workspace_id=UUID(draft["workspace_id"]),
        )
    return True


# ---------- processing ----------


async def process_delivery(engine: AsyncEngine, delivery_id: UUID, settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    async with engine.begin() as conn:
        await ingress_scope(conn)
        delivery = await fetch_one(
            conn, "SELECT * FROM whatsapp_webhook_delivery WHERE id = :id FOR UPDATE", {"id": delivery_id}
        )
        if delivery is None or delivery["state"] == "processed":
            return
        try:
            messages, statuses = wa.parse_webhook(
                json.loads(delivery["body"]),
                expected_phone_number_id=settings.whatsapp_phone_number_id,
                expected_waba_id=settings.whatsapp_waba_id,
            )
        except (wa.WebhookRejected, ValueError) as exc:
            await execute(
                conn,
                "UPDATE whatsapp_webhook_delivery SET state = 'failed', processed_at = now() WHERE id = :id",
                {"id": delivery_id},
            )
            log.warning("whatsapp delivery %s rejected: %s", delivery_id, exc)
            return
        for m in messages:
            row = await fetch_one(
                conn,
                """
                INSERT INTO whatsapp_inbound (id, provider_message_id, delivery_id, wa_id, phone_number_id,
                                              message_type, payload, provider_timestamp)
                VALUES (:id, :pmid, :d, :wa, :pn, :t, CAST(:p AS jsonb), :ts)
                ON CONFLICT (provider_message_id) DO NOTHING RETURNING id
                """,
                {
                    "id": uuid.uuid4(),
                    "pmid": m.provider_message_id,
                    "d": delivery_id,
                    "wa": m.wa_id,
                    "pn": m.phone_number_id,
                    "t": m.message_type,
                    "p": jsonb(m.raw),
                    "ts": m.provider_timestamp,
                },
            )
            if row is not None:
                # One durable routing job per message, committed with the row: a routing failure is retried,
                # never lost when the delivery is marked processed.
                await set_local(conn, "app.job_dispatch", "on")
                await execute(
                    conn,
                    "INSERT INTO job (id, workspace_id, kind, payload, idempotency_key) VALUES "
                    "(:id, NULL, 'whatsapp_route', CAST(:p AS jsonb), :k) ON CONFLICT (idempotency_key) DO NOTHING",
                    {"id": uuid.uuid4(), "p": jsonb({"inbound_id": str(row["id"])}), "k": f"wa_route:{row['id']}"},
                )
                await execute(
                    conn,
                    """
                    INSERT INTO whatsapp_contact (wa_id, last_inbound_at) VALUES (:w, now())
                    ON CONFLICT (wa_id) DO UPDATE SET last_inbound_at = now(), updated_at = now()
                    """,
                    {"w": m.wa_id},
                )
        for s in statuses:
            await apply_status(conn, s)
        await execute(
            conn,
            "UPDATE whatsapp_webhook_delivery SET state = 'processed', processed_at = now() WHERE id = :id",
            {"id": delivery_id},
        )


STATUS_RANK = {"sent": 1, "delivered": 2, "read": 3, "failed": 4}


async def apply_status(conn: AsyncConnection, s: wa.StatusEvent) -> None:
    row = await fetch_one(
        conn,
        """
        INSERT INTO whatsapp_status_event (id, provider_message_id, status, provider_timestamp, payload)
        VALUES (:id, :p, :s, :ts, CAST(:raw AS jsonb)) ON CONFLICT (provider_message_id, status) DO NOTHING
        RETURNING id
        """,
        {
            "id": uuid.uuid4(),
            "p": s.provider_message_id,
            "s": s.status,
            "ts": s.provider_timestamp,
            "raw": jsonb(s.raw),
        },
    )
    if row is None or s.status not in STATUS_RANK:
        return
    out = await fetch_one(
        conn,
        "SELECT id, state FROM whatsapp_outbound WHERE provider_message_id = :p FOR UPDATE",
        {"p": s.provider_message_id},
    )
    if out is None:
        return
    if STATUS_RANK.get(out["state"], 0) >= STATUS_RANK[s.status] and out["state"] != "uncertain":
        return
    err = None
    if s.status == "failed":
        errors = s.raw.get("errors") or []
        err = json.dumps(errors)[:500] if errors else "failed"
    await execute(
        conn,
        "UPDATE whatsapp_outbound SET state = :s, status_at = now(), updated_at = now(), "
        "last_error = coalesce(:e, last_error) WHERE id = :id",
        {"s": s.status, "e": err, "id": out["id"]},
    )


async def _set_inbound(
    conn: AsyncConnection,
    inbound_id: UUID,
    state: str,
    *,
    workspace_id: UUID | None = None,
    user_id: UUID | None = None,
    result: Any = None,
    error: str | None = None,
) -> None:
    await execute(
        conn,
        "UPDATE whatsapp_inbound SET state = :s, workspace_id = coalesce(:ws, workspace_id), "
        "user_id = coalesce(:uid, user_id), result = CAST(:r AS jsonb), error = :e, updated_at = now() "
        "WHERE id = :id",
        {
            "s": state,
            "ws": workspace_id,
            "uid": user_id,
            "r": jsonb(result) if result is not None else None,
            "e": error,
            "id": inbound_id,
        },
    )


async def _consume_link(conn: AsyncConnection, msg: wa.InboundMessage, code: str) -> str:
    challenge = await fetch_one(
        conn,
        "SELECT * FROM link_challenge WHERE code_digest = :d FOR UPDATE",
        {"d": token_hash(_norm_code(code))},
    )
    if challenge is None or challenge["consumed_at"] is not None or challenge["expires_at"] <= utcnow():
        return "That link code is not valid or has expired. Create a new code on the website."
    existing = await fetch_one(
        conn,
        "SELECT user_id FROM channel_identity WHERE provider = 'whatsapp' AND provider_contact_id = :w",
        {"w": msg.wa_id},
    )
    if existing is not None and existing["user_id"] != challenge["user_id"]:
        return "This WhatsApp number is already linked to another TradeScribe account."
    await execute(
        conn,
        "UPDATE link_challenge SET consumed_at = now(), consumed_wa_id = :w WHERE id = :id",
        {"w": msg.wa_id, "id": challenge["id"]},
    )
    if existing is None:
        await execute(
            conn,
            """
            INSERT INTO channel_identity (id, user_id, provider, provider_contact_id, normalised_phone, verified_at)
            VALUES (:id, :uid, 'whatsapp', :w, :p, now())
            """,
            {"id": uuid.uuid4(), "uid": challenge["user_id"], "w": msg.wa_id, "p": "+" + msg.wa_id},
        )
    await execute(
        conn,
        "UPDATE whatsapp_contact SET user_id = :uid, active_workspace_id = NULL, updated_at = now() WHERE wa_id = :w",
        {"uid": challenge["user_id"], "w": msg.wa_id},
    )
    return "WhatsApp linked to your TradeScribe account."


async def _memberships(conn: AsyncConnection, user_id: UUID) -> list[dict[str, Any]]:
    await set_scope(conn, workspace_id=None, user_id=user_id)
    return await fetch_all(
        conn,
        """
        SELECT m.workspace_id, w.business_name FROM membership m JOIN workspace w ON w.id = m.workspace_id
        WHERE m.user_id = :uid AND m.status = 'active' AND NOT w.is_sample ORDER BY w.business_name, w.id
        """,
        {"uid": user_id},
    )


def _actor(user_id: UUID, wa_id: str) -> Actor:
    return Actor(
        user_id=user_id, session_id=NO_SESSION, is_sample=False, phone=None, display_name=None, preferred_language=None
    )


async def route_inbound(engine: AsyncEngine, settings: Settings, inbound_id: UUID) -> None:
    """Route one stored inbound message. Idempotent: only rows still 'received' are routed, and every downstream
    effect (link consume, intake, confirm) is keyed by the provider message id, so a retried job acts once."""
    async with engine.begin() as conn:
        await ingress_scope(conn)
        row = await fetch_one(conn, "SELECT * FROM whatsapp_inbound WHERE id = :id FOR UPDATE", {"id": inbound_id})
        if row is None or row["state"] != "received":
            return
        msg = wa.parse_message(row["payload"], row["phone_number_id"])
        if msg is None:
            await _set_inbound(conn, inbound_id, "ignored", error="unparseable stored message")
            return
        if msg.message_type == "text" and msg.text and (m := LINK_RE.match(msg.text)):
            reply = await _consume_link(conn, msg, m.group(1))
            await _set_inbound(conn, inbound_id, "routed", result={"link": reply})
            await _reply_text(conn, msg, "link", reply)
            return
        ident = await fetch_one(
            conn,
            "SELECT user_id FROM channel_identity WHERE provider = 'whatsapp' AND provider_contact_id = :w",
            {"w": msg.wa_id},
        )
        if ident is None:
            # Unknown sender: onboarding only, no business data.
            await _set_inbound(conn, inbound_id, "onboarding")
            await _reply_text(conn, msg, "onboarding", ONBOARDING_TEXT)
            return
        user_id = ident["user_id"]
        members = await _memberships(conn, user_id)
        await ingress_scope(conn)
        contact = await fetch_one(conn, "SELECT * FROM whatsapp_contact WHERE wa_id = :w FOR UPDATE", {"w": msg.wa_id})
        valid = {m["workspace_id"]: m for m in members}
        button = wa.parse_button_id(msg.button_id) if msg.button_id else None
        selected: UUID | None = None
        if (button and button["action"] == "select_workspace") or (
            msg.text and msg.text.strip().isdigit() and len(members) > 1
        ):
            if button:
                try:
                    choice = UUID(button["workspace_id"])
                except ValueError:
                    choice = None
            else:
                idx = int(msg.text.strip()) - 1  # type: ignore[union-attr]
                choice = members[idx]["workspace_id"] if 0 <= idx < len(members) else None
            if choice in valid:
                await execute(
                    conn,
                    "UPDATE whatsapp_contact SET user_id = :u, active_workspace_id = :ws, "
                    "updated_at = now() WHERE wa_id = :w",
                    {"u": user_id, "ws": choice, "w": msg.wa_id},
                )
                await _set_inbound(
                    conn,
                    inbound_id,
                    "routed",
                    user_id=user_id,
                    workspace_id=choice,
                    result={"selected_workspace": str(choice)},
                )
                await _reply_text(conn, msg, "selected", f"Active business: {valid[choice]['business_name']}.", choice)
            else:
                await _set_inbound(conn, inbound_id, "ignored", user_id=user_id, error="invalid selection")
                await _reply_text(conn, msg, "badselect", "That choice is not one of your businesses.")
            return
        if not members:
            await _set_inbound(conn, inbound_id, "onboarding", user_id=user_id)
            await _reply_text(
                conn,
                msg,
                "nomember",
                "Your account has no active business. Ask the owner to invite "
                "you, or create a business on the website.",
            )
            return
        if len(members) == 1:
            selected = members[0]["workspace_id"]
        elif contact and contact["active_workspace_id"] in valid:
            selected = contact["active_workspace_id"]
        if button and button["action"] in ("confirm", "cancel"):
            pass  # buttons act on the draft's own business, never the chat's current selection
        elif selected is None:
            await _set_inbound(conn, inbound_id, "awaiting_selection", user_id=user_id)
            await enqueue_outbound(
                conn,
                logical_key=f"reply:{msg.provider_message_id}:select",
                to_wa_id=msg.wa_id,
                message_type="text",
                body={
                    "text": "Which business is this for? Reply with the number, then send your message again:\n"
                    + "\n".join(f"{i + 1}. {m['business_name']}" for i, m in enumerate(members))
                },
            )
            return
    if button and button["action"] in ("confirm", "cancel"):
        await _handle_button(engine, inbound_id, msg, user_id, button)
        return
    assert selected is not None
    await _ingest(engine, settings, inbound_id, msg, user_id, selected)


async def _handle_button(
    engine: AsyncEngine, inbound_id: UUID, msg: wa.InboundMessage, user_id: UUID, button: dict[str, Any]
) -> None:
    actor = _actor(user_id, msg.wa_id)
    try:
        draft_id = UUID(button["draft_id"])
        async with engine.begin() as conn:
            await set_scope(conn, workspace_id=None, user_id=user_id)
            found = await fetch_one(
                conn,
                "SELECT workspace_id FROM draft WHERE id = :id AND created_by = :uid",
                {"id": draft_id, "uid": user_id},
            )
        if found is None:
            raise not_found("Draft")
        ws = found["workspace_id"]
        if button["action"] == "confirm":
            out = await drafts.confirm_draft(
                engine,
                actor,
                draft_id,
                ws,
                {
                    "revision": button["revision"],
                    "preview_hash": button["preview_hash"],
                    "idempotency_key": f"wa:{msg.provider_message_id}",
                },
            )
            text = f"Saved {out['receipt']['short_ref']}: {out['receipt']['summary']}"
            result: dict[str, Any] = {"receipt_id": out["receipt"]["id"], "draft_id": str(draft_id)}
        else:
            await drafts.cancel_draft(engine, actor, draft_id, ws)
            text, result = "Draft cancelled. Nothing was saved.", {"cancelled": str(draft_id)}
        state, error = "routed", None
    except AppError as exc:
        ws = None
        text = exc.message
        if exc.code == "preview_changed":
            text = "Something changed. A fresh preview follows; review it and confirm again."
        result, state, error = {"error": exc.code}, "routed", exc.code
        refreshed = exc.details.get("draft") if isinstance(exc.details, dict) else None
        if isinstance(refreshed, dict) and refreshed.get("can_confirm"):
            await send_draft_preview(engine, user_id, refreshed)
    async with engine.begin() as conn:
        await ingress_scope(conn)
        await _set_inbound(conn, inbound_id, state, user_id=user_id, workspace_id=ws, result=result, error=error)
        await _reply_text(conn, msg, "button", text, ws)


async def _reply_draft_id(engine: AsyncEngine, context_id: str | None) -> UUID | None:
    """Map a WhatsApp reply to one of our preview messages back to its draft."""
    if not context_id:
        return None
    async with engine.begin() as conn:
        await ingress_scope(conn)
        row = await fetch_one(
            conn,
            "SELECT logical_key FROM whatsapp_outbound WHERE provider_message_id = :p AND logical_key LIKE 'preview:%'",
            {"p": context_id},
        )
    if row is None:
        return None
    try:
        return UUID(row["logical_key"].split(":")[1])
    except (IndexError, ValueError):
        return None


async def _ingest(
    engine: AsyncEngine, settings: Settings, inbound_id: UUID, msg: wa.InboundMessage, user_id: UUID, ws: UUID
) -> None:
    """Hand text/audio to the shared intake pipeline (slice 2). Never forks interpretation or posting."""
    from app.artifacts import build_artifact_store
    from app.channels.media import MediaError, download_media
    from app.voice.ingest import SourceEnvelope, ingest_source

    if msg.message_type not in ("text", "audio"):
        async with engine.begin() as conn:
            await ingress_scope(conn)
            await _set_inbound(
                conn,
                inbound_id,
                "ignored",
                user_id=user_id,
                workspace_id=ws,
                error=f"unsupported type {msg.message_type}",
            )
            await _reply_text(conn, msg, "unsupported", "Please send a voice note or a text message.", ws)
        return
    audio = None
    if msg.message_type == "audio":
        try:
            # Network fetch happens outside any database transaction.
            audio = await download_media(settings, msg.media_id or "")
        except MediaError as exc:
            async with engine.begin() as conn:
                await ingress_scope(conn)
                await _set_inbound(conn, inbound_id, "failed", user_id=user_id, workspace_id=ws, error=str(exc))
                await _reply_text(conn, msg, "media", "Could not receive that voice note. Please send it again.", ws)
            return
    env = SourceEnvelope(
        channel="whatsapp",
        kind=msg.message_type,
        provider_message_id=msg.provider_message_id,
        text=msg.text if msg.message_type == "text" else None,
        audio=audio,
        reply_to_draft_id=await _reply_draft_id(engine, msg.context_id),
        provider_timestamp=msg.provider_timestamp,
    )
    try:
        result = await ingest_source(engine, build_artifact_store(settings), _actor(user_id, msg.wa_id), ws, env)
        state, error = "routed", None
    except AppError as exc:
        result, state, error = {"error": exc.code}, "failed", exc.message
    async with engine.begin() as conn:
        await ingress_scope(conn)
        await _set_inbound(conn, inbound_id, state, user_id=user_id, workspace_id=ws, result=result, error=error)
        if state == "failed":
            await _reply_text(conn, msg, "ingest", f"Could not accept that message: {error}", ws)
            return
        await set_local(conn, "app.job_dispatch", "on")
        await execute(
            conn,
            "INSERT INTO job (id, workspace_id, kind, payload, idempotency_key) "
            "VALUES (:id, NULL, 'whatsapp_followup', CAST(:p AS jsonb), :k) ON CONFLICT (idempotency_key) DO NOTHING",
            {
                "id": uuid.uuid4(),
                "p": jsonb(
                    {
                        "inbound_id": str(inbound_id),
                        "job_id": result["job_id"],
                        "user_id": str(user_id),
                        "workspace_id": str(ws),
                        "wa_id": msg.wa_id,
                        "provider_message_id": msg.provider_message_id,
                    }
                ),
                "k": f"wa_followup:{inbound_id}",
            },
        )


class FollowupPending(RuntimeError):
    """The intake job has not reached a terminal stage yet; the worker retries with backoff."""


FINAL_STAGES = ("drafted", "answered", "clarification", "rejected", "failed")


async def followup(engine: AsyncEngine, payload: dict[str, Any]) -> str:
    """Send the pipeline's outcome (draft cards, clarification or failure) back to the WhatsApp sender."""
    from app.domain.drafts import get_draft
    from app.voice.queries import job_status

    user_id, ws = UUID(payload["user_id"]), UUID(payload["workspace_id"])
    actor = _actor(user_id, payload["wa_id"])
    try:
        status = await job_status(engine, actor, ws, UUID(payload["job_id"]))
    except AppError as exc:
        status = {"stage": "failed", "error": {"code": exc.code, "message": exc.message}}
    if status["stage"] not in FINAL_STAGES:
        raise FollowupPending(status["stage"])
    pmid = payload["provider_message_id"]
    if status["stage"] in ("drafted", "answered"):
        # Server-generated, honest text ("not saved yet" / the answer); never raw model text.
        if status.get("reply"):
            async with engine.begin() as conn:
                await ingress_scope(conn)
                await enqueue_outbound(
                    conn,
                    logical_key=f"reply:{pmid}:{status['stage']}",
                    to_wa_id=payload["wa_id"],
                    message_type="text",
                    body={"text": str(status["reply"])[:4000]},
                    workspace_id=ws,
                )
        draft_ids = [d["id"] for d in status.get("drafts") or [] if isinstance(d, dict) and d.get("id")]
        for draft_id in draft_ids or status.get("draft_ids") or []:
            try:
                draft = await get_draft(engine, actor, UUID(draft_id), ws)
            except AppError:
                continue
            if draft["status"] in ("awaiting_confirmation", "blocked"):
                await send_draft_preview(engine, user_id, draft)
        return status["stage"]
    if status["stage"] == "clarification":
        clar = status.get("clarification") or {}
        text = status.get("reply") or (clar.get("question") if isinstance(clar, dict) else None)
        text = text or "Please tell me the missing details."
    else:
        err = status.get("error") or {}
        text = (err.get("message") if isinstance(err, dict) else None) or "Could not process that message."
    async with engine.begin() as conn:
        await ingress_scope(conn)
        await enqueue_outbound(
            conn,
            logical_key=f"reply:{pmid}:{status['stage']}",
            to_wa_id=payload["wa_id"],
            message_type="text",
            body={"text": str(text)[:4000]},
            workspace_id=ws,
        )
    return status["stage"]
