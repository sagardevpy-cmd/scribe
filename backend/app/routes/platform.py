from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.db import fetch_all, fetch_one
from app.deps import EngineDep, SettingsDep
from app.domain.values import iso_z, utcnow

log = logging.getLogger("app.ready")
router = APIRouter(prefix="/api")

WORKER_STALE_AFTER = timedelta(seconds=30)


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
async def ready(request: Request, engine: EngineDep) -> JSONResponse:
    database = False
    migrations = None
    last_heartbeat = None
    try:
        async with engine.connect() as conn:
            row = await fetch_one(conn, "SELECT 1 AS ok")
            database = bool(row and row["ok"] == 1)
            versions = await fetch_all(conn, "SELECT version_num FROM alembic_version")
            migrations = ",".join(sorted(r["version_num"] for r in versions)) or None
            hb = await fetch_one(
                conn, "SELECT max(last_heartbeat_at) AS at FROM worker_heartbeat WHERE stopped_at IS NULL"
            )
            last_heartbeat = hb["at"] if hb else None
    except Exception as exc:  # readiness reports dependency state instead of raising
        log.warning("readiness check failed: %s", type(exc).__name__)
    healthy = last_heartbeat is not None and utcnow() - last_heartbeat < WORKER_STALE_AFTER
    is_ready = database and migrations is not None and migrations == request.app.state.head_revision
    body: dict[str, Any] = {
        "status": "ready" if is_ready else "not_ready",
        "database": database,
        "migrations": migrations,
        "worker": {"last_heartbeat_at": iso_z(last_heartbeat), "healthy": healthy},
    }
    return JSONResponse(body, status_code=200 if is_ready else 503)


@router.get("/config")
async def config(settings: SettingsDep) -> dict[str, Any]:
    provider = settings.effective_sms_provider if settings.phone_otp_enabled else None
    labels = {
        "twilio": "SMS via Twilio Verify",
        "log": "Development codes are written to the server log (no real SMS is sent)",
        "test": "Automated test adapter",
        None: "Phone login is not configured on this server",
    }
    return {
        "app_env": settings.app_env,
        "providers": {
            "sms": {"configured": provider is not None, "provider": provider, "label": labels[provider]},
            "speech": {"configured": bool(settings.sarvam_api_key.get_secret_value())},
            "model": {"configured": bool(settings.gemini_api_key.get_secret_value())},
            "whatsapp": {
                "enabled": settings.whatsapp_enabled,
                "configured": settings.whatsapp_outbound_configured,
            },
        },
        "auth": {"methods": ["password", "phone_otp"] if settings.phone_otp_enabled else ["password"]},
        "sample_mode_available": True,
    }
