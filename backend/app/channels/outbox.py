"""Outbound WhatsApp delivery through the Graph API. Delivery state never touches accounting.

State machine: pending -> sending -> sent -> delivered -> read, or failed / uncertain / disabled / blocked_window.
A send whose outcome is unknown (timeout after the request left, crash while 'sending', 5xx) becomes 'uncertain'
and is never resent automatically; a later status callback with the provider id reconciles it.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncEngine

from app.channels.service import ingress_scope
from app.config import Settings, get_settings
from app.db import execute, fetch_one
from app.domain.values import utcnow

log = logging.getLogger("app.channels.outbox")

SERVICE_WINDOW = timedelta(hours=24)


class RetryableSendError(RuntimeError):
    pass


def graph_payload(row: dict[str, Any]) -> dict[str, Any]:
    body = row["body"]
    base: dict[str, Any] = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": row["to_wa_id"]}
    if row["message_type"] == "text":
        return {**base, "type": "text", "text": {"preview_url": False, "body": body["text"]}}
    if row["message_type"] == "interactive":
        return {
            **base,
            "type": "interactive",
            "interactive": {
                "type": "button",
                "body": {"text": body["text"]},
                "action": {
                    "buttons": [
                        {"type": "reply", "reply": {"id": b["id"], "title": b["title"][:20]}}
                        for b in body["buttons"][:3]
                    ]
                },
            },
        }
    return {**base, "type": "template", "template": body["template"]}


def template_payload(row: dict[str, Any], settings: Settings) -> dict[str, Any]:
    text = str(row["body"].get("text") or "")[:1000]
    return {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": row["to_wa_id"],
        "type": "template",
        "template": {
            "name": settings.whatsapp_template_name,
            "language": {"code": settings.whatsapp_template_language},
            "components": [{"type": "body", "parameters": [{"type": "text", "text": text}]}],
        },
    }


def document_payload(row: dict[str, Any], settings: Settings, media_id: str, use_template: bool) -> dict[str, Any]:
    body = row["body"]
    doc = {"id": media_id, "filename": body.get("filename") or "document.pdf"}
    base = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": row["to_wa_id"]}
    caption = str(body.get("text") or "")[:1000]
    if use_template:
        return {
            **base,
            "type": "template",
            "template": {
                "name": settings.whatsapp_document_template_name,
                "language": {"code": settings.whatsapp_template_language},
                "components": [
                    {"type": "header", "parameters": [{"type": "document", "document": doc}]},
                    {"type": "body", "parameters": [{"type": "text", "text": caption}]},
                ],
            },
        }
    return {**base, "type": "document", "document": {**doc, "caption": caption}}


async def _document_bytes(engine: AsyncEngine, settings: Settings, row: dict[str, Any]) -> bytes:
    """Read the canonical PDF through the artifact store under the outbound row's own workspace scope."""
    from app.artifacts import build_artifact_store
    from app.db import set_scope

    async with engine.begin() as conn:
        await set_scope(conn, workspace_id=row["workspace_id"], user_id=None)
        _, data = await build_artifact_store(settings).get(conn, UUID(row["body"]["artifact_id"]))
    return data


async def _upload_document(
    engine: AsyncEngine, settings: Settings, client: httpx.AsyncClient, row: dict[str, Any], headers: dict[str, str]
) -> str | None:
    """Upload the PDF to /{phone_number_id}/media. No message exists yet, so any failure here is safe to retry."""
    try:
        data = await _document_bytes(engine, settings, row)
    except Exception as exc:  # missing/corrupt artifact: nothing was sent
        await _update(engine, row["id"], state="failed", last_error=f"document unavailable: {type(exc).__name__}")
        return None
    url = (
        f"{settings.whatsapp_graph_base_url.rstrip('/')}/{settings.whatsapp_graph_version}/"
        f"{settings.whatsapp_phone_number_id}/media"
    )
    filename = row["body"].get("filename") or "document.pdf"
    try:
        resp = await client.post(
            url,
            headers=headers,
            data={"messaging_product": "whatsapp", "type": "application/pdf"},
            files={"file": (filename, data, "application/pdf")},
        )
        media_id = resp.json().get("id") if resp.status_code == 200 else None
    except (httpx.HTTPError, ValueError) as exc:
        await _update(engine, row["id"], state="pending", last_error=f"media upload failed: {type(exc).__name__}")
        raise RetryableSendError("media upload failed") from exc
    if not media_id:
        if 400 <= resp.status_code < 500 and resp.status_code != 429:
            await _update(engine, row["id"], state="failed", last_error=f"media upload rejected ({resp.status_code})")
            return None
        await _update(engine, row["id"], state="pending", last_error=f"media upload failed ({resp.status_code})")
        raise RetryableSendError("media upload failed")
    return str(media_id)


async def _update(engine: AsyncEngine, out_id: UUID, **fields: Any) -> None:
    sets = ", ".join(f"{k} = :{k}" for k in fields)
    async with engine.begin() as conn:
        await ingress_scope(conn)
        await execute(
            conn, f"UPDATE whatsapp_outbound SET {sets}, updated_at = now() WHERE id = :id", {**fields, "id": out_id}
        )


async def send_outbound(
    engine: AsyncEngine,
    out_id: UUID,
    settings: Settings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> str:
    settings = settings or get_settings()
    async with engine.begin() as conn:
        await ingress_scope(conn)
        row = await fetch_one(conn, "SELECT * FROM whatsapp_outbound WHERE id = :id FOR UPDATE", {"id": out_id})
        if row is None:
            return "missing"
        if row["state"] == "sending":
            # A previous attempt may have reached Meta before a crash: never resend blindly.
            await execute(
                conn,
                "UPDATE whatsapp_outbound SET state = 'uncertain', updated_at = now(), "
                "last_error = 'attempt interrupted; outcome unknown' WHERE id = :id",
                {"id": out_id},
            )
            return "uncertain"
        if row["state"] != "pending":
            return row["state"]
        if not settings.whatsapp_outbound_configured:
            reason = (
                "WhatsApp credentials not configured"
                if settings.whatsapp_enabled
                else "WhatsApp channel disabled (WHATSAPP_ENABLED=false)"
            )
            await execute(
                conn,
                "UPDATE whatsapp_outbound SET state = 'disabled', updated_at = now(), last_error = :e WHERE id = :id",
                {"id": out_id, "e": reason},
            )
            return "disabled"
        use_template = False
        if row["message_type"] != "template":
            contact = await fetch_one(
                conn, "SELECT last_inbound_at FROM whatsapp_contact WHERE wa_id = :w", {"w": row["to_wa_id"]}
            )
            if (
                contact is None
                or contact["last_inbound_at"] is None
                or contact["last_inbound_at"] < utcnow() - SERVICE_WINDOW
            ):
                template_name = (
                    settings.whatsapp_document_template_name
                    if row["message_type"] == "document"
                    else settings.whatsapp_template_name
                )
                if not template_name:
                    await execute(
                        conn,
                        "UPDATE whatsapp_outbound SET state = 'blocked_window', updated_at = now(), "
                        "last_error = 'outside the 24-hour service window and no template is configured' "
                        "WHERE id = :id",
                        {"id": out_id},
                    )
                    return "blocked_window"
                # Outside the window only an approved template may be sent; buttons are dropped, the text is kept.
                use_template = True
        await execute(
            conn,
            "UPDATE whatsapp_outbound SET state = 'sending', attempts = attempts + 1, "
            "updated_at = now() WHERE id = :id",
            {"id": out_id},
        )
    # The 'sending' mark is committed before any network call.
    url = (
        f"{settings.whatsapp_graph_base_url.rstrip('/')}/{settings.whatsapp_graph_version}/"
        f"{settings.whatsapp_phone_number_id}/messages"
    )
    headers = {"Authorization": f"Bearer {settings.whatsapp_access_token.get_secret_value()}"}
    try:
        async with httpx.AsyncClient(transport=transport, timeout=settings.whatsapp_send_timeout_seconds) as client:
            if row["message_type"] == "document":
                media_id = await _upload_document(engine, settings, client, row, headers)
                if media_id is None:
                    return "failed"
                body = document_payload(row, settings, media_id, use_template)
            else:
                body = template_payload(row, settings) if use_template else graph_payload(row)
            resp = await client.post(url, json=body, headers=headers)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        # The request never left: safe to retry under the same row.
        await _update(engine, out_id, state="pending", last_error=f"connect failed: {type(exc).__name__}")
        raise RetryableSendError("connect failed") from exc
    except httpx.HTTPError as exc:
        await _update(engine, out_id, state="uncertain", last_error=f"outcome unknown: {type(exc).__name__}")
        return "uncertain"
    if resp.status_code == 429:
        await _update(engine, out_id, state="pending", last_error="rate limited (429)")
        raise RetryableSendError("rate limited")
    if resp.status_code >= 500:
        await _update(engine, out_id, state="uncertain", last_error=f"provider {resp.status_code}; outcome unknown")
        return "uncertain"
    if resp.status_code >= 400:
        await _update(engine, out_id, state="failed", last_error=f"provider {resp.status_code}: {resp.text[:300]}")
        return "failed"
    try:
        provider_id = resp.json()["messages"][0]["id"]
    except (ValueError, KeyError, IndexError, TypeError):
        await _update(engine, out_id, state="uncertain", last_error="accepted without a message id")
        return "uncertain"
    await _update(engine, out_id, state="sent", provider_message_id=str(provider_id), sent_at=utcnow(), last_error=None)
    return "sent"
