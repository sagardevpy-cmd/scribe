from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response

from app.artifacts import build_artifact_store
from app.config import Settings, get_settings
from app.db import create_engine
from app.errors import envelope, install_error_handlers
from app.migrate import head_revision
from app.passwords import Argon2Passwords
from app.routes import activity, auth, business, money, platform, undo, workspaces
from app.routes import conversations as s2_conversations
from app.routes import dayclose as s4_dayclose
from app.routes import documents as s3_documents
from app.routes import messages as s2_messages
from app.routes import notifications as s4_notifications
from app.routes import reports as s3_reports
from app.routes import team as s4_team
from app.routes import whatsapp as s4_whatsapp
from app.security import CsrfMiddleware
from app.sms import build_sms_adapter

log = logging.getLogger("app")

RESERVED_PREFIXES = ("api", "webhooks")


def _mount_spa(app: FastAPI, dist: Path) -> None:
    root = dist.resolve()
    index = root / "index.html"

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa(full_path: str, request: Request) -> Response:
        first = full_path.split("/", 1)[0]
        if first in RESERVED_PREFIXES:
            return JSONResponse(envelope("not_found", "Not found."), status_code=404)
        if full_path:
            candidate = (root / full_path).resolve()
            if candidate.is_relative_to(root) and candidate.is_file():
                headers = {"Cache-Control": "public, max-age=31536000, immutable"} if first == "assets" else {}
                return FileResponse(candidate, headers=headers)
        if index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return JSONResponse(envelope("not_found", "Not found."), status_code=404)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(level=settings.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s %(message)s")
    engine = create_engine(settings.database_url, settings.db_pool_size)

    @asynccontextmanager
    async def lifespan(app_: FastAPI) -> AsyncIterator[None]:
        worker = None
        if settings.run_worker_in_process:
            from app.worker import start_in_process

            worker = await start_in_process(settings)
        app_.state.in_process_worker = worker
        try:
            yield
        finally:
            if worker is not None:
                await worker.stop()
            await engine.dispose()

    app = FastAPI(
        title="TradeScribe", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url="/api/openapi.json"
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.sms = build_sms_adapter(settings)
    app.state.passwords = Argon2Passwords()
    app.state.head_revision = head_revision()
    app.state.artifacts = build_artifact_store(settings)
    if settings.sms_otp_provider and app.state.sms is None:
        log.warning(
            "SMS_OTP_PROVIDER=%s is not usable in APP_ENV=%s or lacks credentials; phone login is unavailable",
            settings.sms_otp_provider,
            settings.app_env,
        )

    install_error_handlers(app)
    app.add_middleware(CsrfMiddleware, settings=settings)
    canonical = settings.canonical_url.rstrip("/")
    if canonical:

        @app.middleware("http")
        async def to_canonical(request: Request, call_next):  # type: ignore[no-untyped-def]
            # A secondary deployment only forwards visitors; /api/health stays local for the platform health check.
            if request.url.path == "/api/health":
                return await call_next(request)
            target = canonical + request.url.path + (f"?{request.url.query}" if request.url.query else "")
            return RedirectResponse(target, status_code=308)

    for module in (platform, auth, workspaces, business, money):
        app.include_router(module.router)
    for module in (s4_dayclose, s4_notifications, s4_team, s4_whatsapp):
        app.include_router(module.router)
    for module in (s2_messages, s2_conversations):
        app.include_router(module.router)
    for module in (s3_documents, s3_reports, activity, undo):
        app.include_router(module.router)

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    async def api_not_found(rest: str) -> JSONResponse:
        return JSONResponse(envelope("not_found", "Not found."), status_code=404)

    if settings.frontend_dist.is_dir():
        _mount_spa(app, settings.frontend_dist)
    return app


app = create_app()
