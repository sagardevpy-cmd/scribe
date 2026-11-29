from __future__ import annotations

import hmac
import json
import logging
from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response

from app.channels import service
from app.channels import whatsapp as wa
from app.deps import ActorDep, EngineDep, SettingsDep
from app.errors import AppError, envelope

log = logging.getLogger("app.webhooks.whatsapp")

router = APIRouter()


def _disabled() -> JSONResponse:
    return JSONResponse(envelope("not_found", "Not found."), status_code=404)


def _require_enabled(settings: SettingsDep) -> None:
    # D39: with WHATSAPP_ENABLED off the channel API does not exist, whatever credentials are present.
    if not settings.whatsapp_enabled:
        raise AppError(404, "whatsapp_disabled", "WhatsApp is not available on this service.")


@router.get("/webhooks/whatsapp")
async def verify(
    settings: SettingsDep,
    mode: str | None = Query(None, alias="hub.mode"),
    token: str | None = Query(None, alias="hub.verify_token"),
    challenge: str | None = Query(None, alias="hub.challenge", max_length=200),
) -> Response:
    if not settings.whatsapp_enabled:
        return _disabled()
    expected = settings.whatsapp_verify_token.get_secret_value()
    if not expected:
        return JSONResponse(envelope("not_found", "Not found."), status_code=404)
    if (
        not expected
        or mode != "subscribe"
        or token is None
        or challenge is None
        or not hmac.compare_digest(token.encode(), expected.encode())
    ):
        return JSONResponse(envelope("forbidden", "Verification failed."), status_code=403)
    return PlainTextResponse(challenge)


@router.post("/webhooks/whatsapp")
async def receive(request: Request, engine: EngineDep, settings: SettingsDep) -> Response:
    if not settings.whatsapp_enabled:
        return _disabled()
    if not settings.whatsapp_inbound_configured:
        return JSONResponse(envelope("not_configured", "WhatsApp channel is not configured."), status_code=503)
    declared = request.headers.get("content-length")
    if declared is not None and (not declared.isdigit() or int(declared) > settings.whatsapp_max_body_bytes):
        return JSONResponse(envelope("payload_too_large", "Body too large."), status_code=413)
    raw = b""
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > settings.whatsapp_max_body_bytes:
            return JSONResponse(envelope("payload_too_large", "Body too large."), status_code=413)
    # Signature is checked on the exact raw bytes before any parsing or routing.
    if not wa.verify_signature(
        raw, request.headers.get("x-hub-signature-256"), settings.whatsapp_app_secret.get_secret_value()
    ):
        return JSONResponse(envelope("invalid_signature", "Signature check failed."), status_code=401)
    try:
        body = json.loads(raw)
        wa.parse_webhook(
            body, expected_phone_number_id=settings.whatsapp_phone_number_id, expected_waba_id=settings.whatsapp_waba_id
        )
    except (ValueError, wa.WebhookRejected) as exc:
        log.warning("whatsapp webhook rejected: %s", exc)
        return JSONResponse(envelope("rejected", "Webhook rejected."), status_code=400)
    await service.receive_webhook(engine, settings, raw)
    return JSONResponse({"status": "received"})


@router.post("/api/link-challenges", status_code=201)
async def link_challenge(engine: EngineDep, settings: SettingsDep, actor: ActorDep) -> dict[str, Any]:
    _require_enabled(settings)
    return await service.create_link_challenge(engine, settings, actor)


@router.get("/api/channel-identities")
async def channel_identities(engine: EngineDep, settings: SettingsDep, actor: ActorDep) -> dict[str, Any]:
    _require_enabled(settings)
    return await service.list_channel_identities(engine, actor)


@router.post("/api/channel-identities/whatsapp/unlink")
async def unlink(engine: EngineDep, settings: SettingsDep, actor: ActorDep) -> dict[str, Any]:
    _require_enabled(settings)
    return await service.unlink_whatsapp(engine, actor)
