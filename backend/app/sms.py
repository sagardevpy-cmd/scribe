from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from collections import defaultdict
from typing import ClassVar, Protocol

import httpx

from app.config import Settings
from app.errors import AppError

log = logging.getLogger("app.sms")

TWILIO_VERIFY_BASE = "https://verify.twilio.com/v2"


def provider_unavailable(provider: str = "sms") -> AppError:
    return AppError(
        503,
        "provider_unavailable",
        "Phone verification is not available right now.",
        {"provider": provider},
    )


def mask_phone(phone: str) -> str:
    if phone.startswith("+91") and len(phone) == 13:
        return "+91" + "*" * 6 + phone[-4:]
    if len(phone) <= 6:
        return "*" * len(phone)
    return phone[:3] + "*" * (len(phone) - 7) + phone[-4:]


class SmsAdapter(Protocol):
    name: str
    generates_code_locally: bool

    async def send(self, phone: str, code: str | None) -> None: ...

    async def check(self, phone: str, code: str) -> bool: ...


def generate_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def code_digest(key: bytes, challenge_id: str, code: str) -> str:
    return hmac.new(key, f"{challenge_id}:{code}".encode(), hashlib.sha256).hexdigest()


class LogSmsAdapter:
    name = "log"
    generates_code_locally = True

    async def send(self, phone: str, code: str | None) -> None:
        log.warning("DEV OTP (log adapter, not a real SMS) for %s: %s", mask_phone(phone), code)

    async def check(self, phone: str, code: str) -> bool:  # pragma: no cover - digest path is used
        return False


class TestSmsAdapter:
    """In-memory adapter for automated tests only."""

    name = "test"
    generates_code_locally = True
    outbox: ClassVar[dict[str, list[str]]] = defaultdict(list)

    async def send(self, phone: str, code: str | None) -> None:
        assert code is not None
        self.outbox[phone].append(code)

    async def check(self, phone: str, code: str) -> bool:  # pragma: no cover - digest path is used
        return False

    @classmethod
    def last_code(cls, phone: str) -> str:
        return cls.outbox[phone][-1]

    @classmethod
    def reset(cls) -> None:
        cls.outbox.clear()


class TwilioVerifyAdapter:
    name = "twilio"
    generates_code_locally = False

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self._sid = settings.twilio_account_sid
        self._token = settings.twilio_auth_token.get_secret_value()
        self._service = settings.twilio_verify_service_sid
        self._client = client

    async def _post(self, path: str, data: dict[str, str]) -> dict:
        url = f"{TWILIO_VERIFY_BASE}/Services/{self._service}/{path}"
        try:
            if self._client is not None:
                resp = await self._client.post(url, data=data, auth=(self._sid, self._token))
            else:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    resp = await client.post(url, data=data, auth=(self._sid, self._token))
        except httpx.HTTPError as exc:
            log.error("twilio verify request failed: %s", type(exc).__name__)
            raise provider_unavailable() from exc
        if resp.status_code == 404 and path == "VerificationCheck":
            return {"status": "not_found"}
        if resp.status_code >= 400:
            log.error("twilio verify returned HTTP %s for %s", resp.status_code, path)
            raise provider_unavailable()
        return resp.json()

    async def send(self, phone: str, code: str | None) -> None:
        await self._post("Verifications", {"To": phone, "Channel": "sms"})

    async def check(self, phone: str, code: str) -> bool:
        body = await self._post("VerificationCheck", {"To": phone, "Code": code})
        return body.get("status") == "approved"


def build_sms_adapter(settings: Settings) -> SmsAdapter | None:
    provider = settings.effective_sms_provider
    if provider == "twilio":
        return TwilioVerifyAdapter(settings)
    if provider == "log":
        return LogSmsAdapter()
    if provider == "test":
        return TestSmsAdapter()
    return None
