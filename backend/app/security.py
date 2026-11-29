from __future__ import annotations

import hmac
import secrets
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from app.config import Settings
from app.errors import envelope

SESSION_COOKIE = "ts_session"
CSRF_COOKIE = "ts_csrf"
CSRF_HEADER = "x-csrf-token"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _origin_of(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}".lower()


def origin_allowed(origin: str, request: Request, settings: Settings) -> bool:
    origin = origin.strip().lower()
    if origin == "null" or "://" not in origin:
        return False
    if origin == _origin_of(settings.app_base_url):
        return True
    host = request.headers.get("host", "").lower()
    return bool(host) and urlsplit(origin).netloc == host


def set_session_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_ttl_days * 86400,
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
        path="/",
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="lax", secure=settings.is_production)


class CsrfMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: FastAPI, settings: Settings):
        super().__init__(app)
        self.settings = settings

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        is_api = path.startswith("/api/")
        if is_api and request.method not in SAFE_METHODS:
            cookie = request.cookies.get(CSRF_COOKIE) or ""
            header = request.headers.get(CSRF_HEADER) or ""
            origin = request.headers.get("origin")
            if (
                not cookie
                or not header
                or not hmac.compare_digest(cookie.encode(), header.encode())
                or (origin is not None and not origin_allowed(origin, request, self.settings))
            ):
                return JSONResponse(
                    envelope("csrf_failed", "This request could not be verified. Reload the page and try again."),
                    status_code=403,
                )
        response = await call_next(request)
        if is_api:
            response.headers.setdefault("Cache-Control", "no-store")
            if request.method == "GET" and CSRF_COOKIE not in request.cookies:
                response.set_cookie(
                    CSRF_COOKIE,
                    secrets.token_urlsafe(32),
                    httponly=False,
                    samesite="lax",
                    secure=self.settings.is_production,
                    path="/",
                )
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        return response
