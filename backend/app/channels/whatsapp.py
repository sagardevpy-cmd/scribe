"""Meta WhatsApp Cloud API wire handling: signature verification and webhook parsing. No database access."""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

MAX_MESSAGES_PER_DELIVERY = 100


class WebhookRejected(ValueError):
    pass


def verify_signature(raw_body: bytes, header: str | None, app_secret: str) -> bool:
    """X-Hub-Signature-256: 'sha256=' + hex HMAC-SHA256 of the raw body keyed with the app secret."""
    if not app_secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), header[len("sha256=") :].strip().lower().encode())


def sign(raw_body: bytes, app_secret: str) -> str:
    return "sha256=" + hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()


def _ts(raw: Any) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(raw), tz=UTC)
    except (TypeError, ValueError, OverflowError):
        return None


@dataclass
class InboundMessage:
    provider_message_id: str
    wa_id: str
    phone_number_id: str
    message_type: str
    text: str | None = None
    media_id: str | None = None
    mime_type: str | None = None
    button_id: str | None = None
    button_title: str | None = None
    context_id: str | None = None
    provider_timestamp: datetime | None = None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class StatusEvent:
    provider_message_id: str
    status: str
    recipient_id: str | None
    provider_timestamp: datetime | None
    raw: dict[str, Any]


def parse_webhook(
    body: Any, *, expected_phone_number_id: str, expected_waba_id: str = ""
) -> tuple[list[InboundMessage], list[StatusEvent]]:
    """Validate the envelope and extract messages and status events for our service number only."""
    if not isinstance(body, dict) or body.get("object") != "whatsapp_business_account":
        raise WebhookRejected("not a WhatsApp Business Account webhook")
    entries = body.get("entry")
    if not isinstance(entries, list):
        raise WebhookRejected("missing entry list")
    messages: list[InboundMessage] = []
    statuses: list[StatusEvent] = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise WebhookRejected("bad entry")
        if expected_waba_id and str(entry.get("id")) != expected_waba_id:
            raise WebhookRejected("unexpected WhatsApp Business Account")
        for change in entry.get("changes") or []:
            if not isinstance(change, dict) or change.get("field") != "messages":
                continue
            value = change.get("value") or {}
            meta = value.get("metadata") or {}
            pnid = str(meta.get("phone_number_id") or "")
            if pnid != expected_phone_number_id:
                raise WebhookRejected("unexpected phone number id")
            for m in value.get("messages") or []:
                if not isinstance(m, dict) or not m.get("id") or not m.get("from"):
                    continue
                mtype = str(m.get("type") or "unknown")
                msg = InboundMessage(
                    provider_message_id=str(m["id"])[:200],
                    wa_id=str(m["from"])[:32],
                    phone_number_id=pnid,
                    message_type=mtype,
                    provider_timestamp=_ts(m.get("timestamp")),
                    context_id=(m.get("context") or {}).get("id"),
                    raw=m,
                )
                if mtype == "text":
                    msg.text = str((m.get("text") or {}).get("body") or "")[:4096]
                elif mtype in ("audio", "voice"):
                    media = m.get("audio") or m.get("voice") or {}
                    msg.message_type = "audio"
                    msg.media_id = media.get("id")
                    msg.mime_type = media.get("mime_type")
                elif mtype == "interactive":
                    inter = m.get("interactive") or {}
                    reply = inter.get("button_reply") or inter.get("list_reply") or {}
                    msg.button_id = str(reply.get("id") or "")[:256]
                    msg.button_title = reply.get("title")
                elif mtype == "button":
                    btn = m.get("button") or {}
                    msg.button_id = str(btn.get("payload") or "")[:256]
                    msg.button_title = btn.get("text")
                    msg.message_type = "interactive"
                messages.append(msg)
            for s in value.get("statuses") or []:
                if not isinstance(s, dict) or not s.get("id") or not s.get("status"):
                    continue
                statuses.append(
                    StatusEvent(
                        provider_message_id=str(s["id"])[:200],
                        status=str(s["status"])[:20],
                        recipient_id=s.get("recipient_id"),
                        provider_timestamp=_ts(s.get("timestamp")),
                        raw=s,
                    )
                )
    if len(messages) + len(statuses) > MAX_MESSAGES_PER_DELIVERY:
        raise WebhookRejected("too many items in one delivery")
    return messages, statuses


# Buttons carry the same confirm fields as the web: draft id, revision and preview hash.
def confirm_button_id(draft_id: str, revision: int, preview_hash: str) -> str:
    return f"c:{draft_id}:{revision}:{preview_hash}"


def cancel_button_id(draft_id: str) -> str:
    return f"x:{draft_id}"


def parse_button_id(button_id: str) -> dict[str, Any] | None:
    parts = button_id.split(":")
    if len(parts) == 4 and parts[0] == "c" and parts[2].isdigit() and len(parts[3]) == 64:
        return {"action": "confirm", "draft_id": parts[1], "revision": int(parts[2]), "preview_hash": parts[3]}
    if len(parts) == 2 and parts[0] == "x":
        return {"action": "cancel", "draft_id": parts[1]}
    if len(parts) == 2 and parts[0] == "ws":
        return {"action": "select_workspace", "workspace_id": parts[1]}
    return None
