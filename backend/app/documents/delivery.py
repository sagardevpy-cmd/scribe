"""Optional farmer document delivery (D34) as a `document_delivery` draft. Confirmation only queues a WhatsApp
outbox request carrying the canonical PDF rendering (document message with a text caption; a text summary only when
no rendering exists); it posts no journal, stock or money.
With WHATSAPP_ENABLED off (D39) the draft stays blocked with reason `whatsapp_disabled`; without credentials,
`not_configured`. Neither path writes an outbox row or simulates a send."""

from __future__ import annotations

from typing import Any, ClassVar
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection

from app.channels.service import enqueue_outbound
from app.config import get_settings
from app.context import WorkspaceContext
from app.db import execute, fetch_one
from app.documents.labels import LANGUAGES, labels_for
from app.documents.money import format_inr
from app.domain.capabilities import DRAFT_CAPABILITY
from app.domain.draft_kinds import HANDLERS, CommitInfo, DraftKind, Evaluation
from app.errors import AppError, validation
from app.identity import normalize_phone
from app.sms import mask_phone

KIND = "document_delivery"
CAPABILITY = "record_payments"
TITLE_KEY = {
    "lot_patti": "title_lot_patti",
    "farmer_daily_patti": "title_daily_patti",
    "buyer_statement": "title_buyer_statement",
}


def summary_text(doc: dict[str, Any], language: str) -> str:
    """Plain text from canonical snapshot amounts only (no links, no rewritten numbers)."""
    snap, L = doc["source_snapshot"], labels_for(language)
    t = snap.get("totals", {})
    lines = [
        f"{snap['business']['name']} — {L[TITLE_KEY[doc['doc_type']]]} {doc['serial']} ({L['revision']} "
        f"{doc['revision']})"
    ]
    if doc["doc_type"] == "lot_patti":
        lines.append(f"{L['lot']} {snap['lot']['ref']} · {snap['lot']['crop']}")
        lines.append(f"{L['gross_total']}: {format_inr(t['gross_paise'])}")
        lines.append(f"{L['farmer_commission']}: {format_inr(t['farmer_commission_paise'])}")
        lines.append(f"{L['labour']}: {format_inr(t['labour_paise'])}")
        lines.append(f"{L['transport']}: {format_inr(t['transport_paise'])}")
        lines.append(f"{L['advance_recovered']}: {format_inr(t['advance_recovered_paise'])}")
        lines.append(f"{L['net_payable']}: {format_inr(t['net_payable_paise'])}")
        lines.append(f"{L['remaining_payable']}: {format_inr(t['remaining_payable_paise'])}")
        if snap["lot"]["open"]:
            lines.append(L["status_open"])
    elif doc["doc_type"] == "farmer_daily_patti":
        lines.append(f"{L['business_date']}: {snap['date']}")
        lines.append(f"{L['gross_total']}: {format_inr(t['gross_paise'])}")
        lines.append(f"{L['farmer_payable_balance']}: {format_inr(snap['closing']['farmer_payable_paise'])}")
        lines.append(f"{L['advance_outstanding']}: {format_inr(snap['closing']['farmer_advance_paise'])}")
    else:
        lines.append(f"{L['business_date']}: {snap['date']}")
        lines.append(f"{L['closing_due']}: {format_inr(snap['closing']['buyer_receivable_paise'])}")
    lines.append(L["no_new_posting"])
    return "\n".join(lines)


class DocumentDelivery(DraftKind):
    kind = KIND
    ECONOMIC = False  # queues a delivery only; allowed after the day is closed
    KEYS: ClassVar[set[str]] = {"document_id", "destination_phone", "channel", "language"}

    def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
        errors: dict[str, str] = {}
        for k in raw:
            if k not in self.KEYS:
                errors[k] = "Unknown field."
        try:
            doc_id = str(UUID(str(raw.get("document_id"))))
        except ValueError:
            doc_id = ""
            errors["document_id"] = "Choose the document."
        phone = ""
        try:
            phone = normalize_phone(str(raw.get("destination_phone") or ""))
        except AppError:
            errors["destination_phone"] = "Enter the farmer's WhatsApp number with country code, e.g. +919812345678."
        if raw.get("channel", "whatsapp") != "whatsapp":
            errors["channel"] = "Only WhatsApp delivery is available."
        language = raw.get("language")
        if language is not None and language not in LANGUAGES:
            errors["language"] = "Use one of hi, en, te, ta, mr, pa, bn."
        if errors:
            raise validation(errors)
        return {"document_id": doc_id, "destination_phone": phone, "channel": "whatsapp", "language": language}

    async def lock(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> None:
        await execute(
            conn,
            "SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))",
            {"k": f"doc-delivery:{payload['document_id']}"},
        )

    async def _doc(self, conn: AsyncConnection, payload: dict[str, Any]) -> dict[str, Any]:
        doc = await fetch_one(conn, "SELECT * FROM document WHERE id = :id", {"id": payload["document_id"]})
        if doc is None:
            raise validation({"document_id": "Document not found."})
        return doc

    async def evaluate(self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any]) -> Evaluation:
        doc = await self._doc(conn, payload)
        language = payload["language"]
        if language is None:
            first = await fetch_one(
                conn,
                "SELECT language FROM document_rendering WHERE document_id = :d ORDER BY created_at LIMIT 1",
                {"d": doc["id"]},
            )
            language = first["language"] if first else "en"
        snap = doc["source_snapshot"]
        party = snap.get("farmer") or snap.get("buyer") or {}
        stored = await fetch_one(conn, "SELECT phone FROM party WHERE id = :id", {"id": party.get("id")})
        stored_phone = stored["phone"] if stored else None
        missing: list[str] = []
        warnings: list[str] = []
        blocked_reason = None
        settings = get_settings()
        if not settings.whatsapp_enabled:
            blocked_reason = "whatsapp_disabled"
            missing.append("whatsapp_disabled")
            warnings.append("WhatsApp delivery is switched off for this service. Download or print the PDF instead.")
        elif not settings.whatsapp_outbound_configured:
            blocked_reason = "not_configured"
            missing.append("whatsapp_not_configured")
            warnings.append(
                "WhatsApp is not configured for this deployment; nothing can be sent. Download or "
                "print the PDF instead."
            )
        if stored_phone and stored_phone != payload["destination_phone"]:
            warnings.append("This number differs from the phone saved on the party profile.")
        latest = await fetch_one(
            conn, "SELECT max(revision) AS r FROM document WHERE logical_key = :k", {"k": doc["logical_key"]}
        )
        if latest and latest["r"] != doc["revision"]:
            warnings.append(f"A newer revision ({latest['r']}) of this document exists.")
        text = summary_text(doc, language)
        preview = {
            "summary": f"Send {doc['serial']} revision {doc['revision']} to {mask_phone(payload['destination_phone'])} "
            "on WhatsApp",
            "effects": ["Queues one WhatsApp message. No money, stock or balances change."],
            "journal_lines": [],
            "warnings": warnings,
            "missing_fields": missing,
            "document": {
                "id": str(doc["id"]),
                "serial": doc["serial"],
                "revision": doc["revision"],
                "type": doc["doc_type"],
            },
            "destination": {
                "channel": "whatsapp",
                "phone_masked": mask_phone(payload["destination_phone"]),
                "matches_party_phone": stored_phone == payload["destination_phone"],
            },
            "eligibility": {"channel_configured": blocked_reason is None, "blocked_reason": blocked_reason},
            "language": language,
            "message_text": text,
        }
        return Evaluation(preview, {"text": text, "language": language})

    async def commit(
        self, conn: AsyncConnection, ctx: WorkspaceContext, payload: dict[str, Any], ev: Evaluation, info: CommitInfo
    ) -> tuple[str, dict[str, Any]]:
        doc = await self._doc(conn, payload)
        logical_key = f"document_delivery:{info.event_id}"
        # Send the canonical PDF rendering of this exact revision; text only if no rendering exists yet.
        rendering = await fetch_one(
            conn,
            "SELECT artifact_id, language FROM document_rendering WHERE document_id = :d "
            "ORDER BY (language = :lang) DESC, created_at LIMIT 1",
            {"d": doc["id"], "lang": ev.plan["language"]},
        )
        to_wa = payload["destination_phone"].lstrip("+")
        if rendering is not None:
            await enqueue_outbound(
                conn,
                logical_key=logical_key,
                to_wa_id=to_wa,
                message_type="document",
                body={
                    "text": ev.plan["text"][:1000],
                    "document_id": str(doc["id"]),
                    "artifact_id": str(rendering["artifact_id"]),
                    "filename": f"{doc['serial']}-r{doc['revision']}-{rendering['language']}.pdf",
                },
                workspace_id=ctx.workspace_id,
            )
        else:
            await enqueue_outbound(
                conn,
                logical_key=logical_key,
                to_wa_id=to_wa,
                message_type="text",
                body={"text": ev.plan["text"][:4000], "document_id": str(doc["id"])},
                workspace_id=ctx.workspace_id,
            )
        row = await fetch_one(
            conn, "SELECT id, state FROM whatsapp_outbound WHERE logical_key = :k", {"k": logical_key}
        )
        delivery = {
            "document_id": str(doc["id"]),
            "serial": doc["serial"],
            "revision": doc["revision"],
            "channel": "whatsapp",
            "phone_masked": mask_phone(payload["destination_phone"]),
            "outbound_id": str(row["id"]) if row else None,
            "state": row["state"] if row else None,
        }
        return f"Queued {doc['serial']} r{doc['revision']} for WhatsApp delivery", {"delivery": delivery}


HANDLERS.setdefault(KIND, DocumentDelivery())
DRAFT_CAPABILITY.setdefault(KIND, CAPABILITY)
