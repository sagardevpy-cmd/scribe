"""S1-02 OTP adapter behaviour and S1-03 no universal code / no fallback when SMS is unconfigured."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from typing import Any

import pytest
from pydantic import SecretStr

from app.identity import token_hash
from app.sms import TestSmsAdapter
from tests.conftest import ApiClient, superuser_sql

PHONE = "+919812345678"
OTHER = "+919876500001"


async def _request(c: ApiClient, phone: str = PHONE) -> dict[str, Any]:
    r = await c.post("/api/auth/otp/request", {"phone": phone})
    assert r.status_code == 202, r.text
    return r.json()


async def _verify(c: ApiClient, challenge_id: str, code: str) -> Any:
    return await c.post("/api/auth/otp/verify", {"challenge_id": challenge_id, "code": code})


def _wrong(code: str) -> str:
    return f"{(int(code) + 1) % 1_000_000:06d}"


async def test_success_sets_session_and_me(client: ApiClient) -> None:
    ch = await _request(client)
    assert set(ch) == {"challenge_id", "expires_at", "resend_available_at"}
    assert ch["expires_at"].endswith("Z")
    code = TestSmsAdapter.last_code(PHONE)
    assert re.fullmatch(r"\d{6}", code)
    r = await _verify(client, ch["challenge_id"], code)
    assert r.status_code == 200
    me = r.json()
    assert me["user"]["phone_masked"] == "+91******5678"
    assert me["user"]["is_sample"] is False
    assert me["memberships"] == []
    set_cookie = r.headers.get("set-cookie", "")
    assert "ts_session=" in set_cookie and "HttpOnly" in set_cookie and "samesite=lax" in set_cookie.lower()
    assert (await client.get("/api/auth/me")).json()["user"]["id"] == me["user"]["id"]

    token = client.http.cookies["ts_session"]
    stored = superuser_sql("SELECT token_hash FROM web_session")
    assert stored == [(token_hash(token),)]
    assert token not in str(stored)
    digests = superuser_sql("SELECT code_digest FROM otp_challenge")
    assert digests[0][0] and code not in digests[0][0] and len(digests[0][0]) == 64


async def test_wrong_code_then_attempts_exhausted(client: ApiClient) -> None:
    ch = await _request(client)
    code = TestSmsAdapter.last_code(PHONE)
    for _ in range(5):
        r = await _verify(client, ch["challenge_id"], _wrong(code))
        assert r.status_code == 400
        assert r.json()["error"]["code"] == "otp_invalid"
    r = await _verify(client, ch["challenge_id"], code)
    assert r.status_code == 400, "the correct code must not work after 5 failed attempts"
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_code_is_single_use(client_factory: Callable[..., ApiClient]) -> None:
    a, b = client_factory(), client_factory()
    ch = await _request(a)
    code = TestSmsAdapter.last_code(PHONE)
    assert (await _verify(a, ch["challenge_id"], code)).status_code == 200
    r = await _verify(b, ch["challenge_id"], code)
    assert r.status_code == 400 and r.json()["error"]["code"] == "otp_invalid"


async def test_expired_code_rejected(client: ApiClient) -> None:
    ch = await _request(client)
    code = TestSmsAdapter.last_code(PHONE)
    superuser_sql("UPDATE otp_challenge SET expires_at = now() - interval '1 second'")
    r = await _verify(client, ch["challenge_id"], code)
    assert r.status_code == 400 and r.json()["error"]["code"] == "otp_invalid"


async def test_expiry_window_is_ten_minutes(client: ApiClient) -> None:
    await _request(client)
    (ttl, resend) = superuser_sql(
        "SELECT extract(epoch FROM expires_at - created_at), extract(epoch FROM resend_available_at - created_at) "
        "FROM otp_challenge"
    )[0]
    assert 599 <= float(ttl) <= 601
    assert 29 <= float(resend) <= 31


async def test_resend_waits_30_seconds_and_supersedes(client: ApiClient) -> None:
    first = await _request(client)
    first_code = TestSmsAdapter.last_code(PHONE)
    r = await client.post("/api/auth/otp/request", {"phone": PHONE})
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
    assert int(r.headers["Retry-After"]) >= 1
    superuser_sql("UPDATE otp_challenge SET resend_available_at = now() - interval '1 second'")
    second = await _request(client)
    second_code = TestSmsAdapter.last_code(PHONE)
    assert (await _verify(client, first["challenge_id"], first_code)).status_code == 400
    assert (await _verify(client, second["challenge_id"], second_code)).status_code == 200


async def test_per_phone_hourly_limit(client: ApiClient) -> None:
    for _ in range(5):
        await _request(client)
        superuser_sql("UPDATE otp_challenge SET resend_available_at = now() - interval '1 second'")
    r = await client.post("/api/auth/otp/request", {"phone": PHONE})
    assert r.status_code == 429


async def test_per_ip_hourly_limit(app_factory: Callable[..., Any], client_factory: Callable[..., ApiClient]) -> None:
    app = app_factory(otp_ip_hourly_limit=3)
    c = client_factory(app, ip="198.51.100.7")
    for i in range(3):
        await _request(c, f"+91987650000{i}")
    r = await c.post("/api/auth/otp/request", {"phone": "+919876500009"})
    assert r.status_code == 429
    other_ip = client_factory(app, ip="198.51.100.8")
    await _request(other_ip, "+919876500009")


async def test_responses_do_not_enumerate_known_phones(client_factory: Callable[..., ApiClient]) -> None:
    known = client_factory()
    await known.login(PHONE)
    a = client_factory(ip="203.0.113.21")
    b = client_factory(ip="203.0.113.22")
    superuser_sql("UPDATE otp_challenge SET resend_available_at = now() - interval '1 second'")
    r_known = await a.post("/api/auth/otp/request", {"phone": PHONE})
    r_new = await b.post("/api/auth/otp/request", {"phone": OTHER})
    assert r_known.status_code == r_new.status_code == 202
    assert set(r_known.json()) == set(r_new.json())
    bad_known = await _verify(a, r_known.json()["challenge_id"], "000000")
    bad_unknown = await _verify(b, "00000000-0000-0000-0000-000000000000", "000000")
    assert bad_known.status_code == bad_unknown.status_code == 400
    assert bad_known.json() == bad_unknown.json()


async def test_invalid_phone_is_422(client: ApiClient) -> None:
    for phone in ("12345", "+91123", "+9101234567890", "abc"):
        r = await client.post("/api/auth/otp/request", {"phone": phone})
        assert r.status_code == 422, phone
        assert "phone" in r.json()["error"]["details"]["fields"]


async def test_logout_revokes_session(client_factory: Callable[..., ApiClient]) -> None:
    c = client_factory()
    await c.login(PHONE)
    token = c.http.cookies["ts_session"]
    r = await c.post("/api/auth/logout")
    assert r.status_code == 204
    replay = client_factory()
    replay.http.cookies.set("ts_session", token)
    assert (await replay.get("/api/auth/me")).status_code == 401
    assert superuser_sql("SELECT count(*) FROM web_session WHERE revoked_at IS NOT NULL")[0][0] == 1


async def test_me_requires_session(client: ApiClient) -> None:
    r = await client.get("/api/auth/me")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "not_authenticated"


# S1-03 -------------------------------------------------------------------------------------------------------------


async def test_unconfigured_sms_is_unavailable(
    app_factory: Callable[..., Any], client_factory: Callable[..., ApiClient]
) -> None:
    app = app_factory(sms_otp_provider="")
    c = client_factory(app)
    cfg = (await c.get("/api/config")).json()
    assert cfg["providers"]["sms"] == {
        "configured": False,
        "provider": None,
        "label": cfg["providers"]["sms"]["label"],
    }
    r = await c.post("/api/auth/otp/request", {"phone": PHONE})
    assert r.status_code == 503
    assert r.json()["error"] == {
        "code": "provider_unavailable",
        "message": r.json()["error"]["message"],
        "details": {"provider": "sms"},
    }
    for code in ("000000", "123456", "111111", "999999"):
        r = await _verify(c, "00000000-0000-0000-0000-000000000000", code)
        assert r.status_code in (400, 503)
    assert superuser_sql("SELECT count(*) FROM otp_challenge")[0][0] == 0
    assert superuser_sql("SELECT count(*) FROM app_user")[0][0] == 0
    assert superuser_sql("SELECT count(*) FROM web_session")[0][0] == 0


@pytest.mark.parametrize(
    ("env", "provider"),
    [("production", "log"), ("development", "test"), ("production", "test"), ("development", "twilio")],
)
async def test_unsafe_or_incomplete_providers_are_disabled(
    app_factory: Callable[..., Any], client_factory: Callable[..., ApiClient], env: str, provider: str
) -> None:
    app = app_factory(app_env=env, sms_otp_provider=provider, app_secret=SecretStr("p" * 48))
    c = client_factory(app, base_url="https://testserver")
    cfg = (await c.get("/api/config")).json()
    assert cfg["providers"]["sms"]["configured"] is False
    r = await c.post("/api/auth/otp/request", {"phone": PHONE})
    assert r.status_code == 503


async def test_log_adapter_logs_random_code_and_accepts_no_fixed_code(
    app_factory: Callable[..., Any], client_factory: Callable[..., ApiClient], caplog: pytest.LogCaptureFixture
) -> None:
    app = app_factory(app_env="development", sms_otp_provider="log")
    c = client_factory(app)
    assert (await c.get("/api/config")).json()["providers"]["sms"]["provider"] == "log"
    with caplog.at_level(logging.WARNING, logger="app.sms"):
        ch = await _request(c)
    records = [r for r in caplog.records if "DEV OTP" in r.getMessage()]
    assert len(records) == 1 and records[0].levelno == logging.WARNING
    code = re.search(r"(\d{6})$", records[0].getMessage()).group(1)  # type: ignore[union-attr]
    assert PHONE not in records[0].getMessage()
    for fixed in ("000000", "123456", "111111"):
        if fixed != code:
            assert (await _verify(c, ch["challenge_id"], fixed)).status_code == 400
    assert (await _verify(c, ch["challenge_id"], code)).status_code == 200


async def test_production_refuses_default_secret(tmp_path: Any) -> None:
    from app.config import Settings

    with pytest.raises(ValueError, match="APP_SECRET"):
        Settings(app_env="production")
    with pytest.raises(ValueError, match="APP_SECRET"):
        Settings(app_env="production", app_secret=SecretStr("short"))
    assert Settings(app_env="production", app_secret=SecretStr("z" * 40)).is_production


async def test_twilio_verify_adapter_contract() -> None:
    import httpx

    from app.config import Settings
    from app.sms import TwilioVerifyAdapter

    seen: list[tuple[str, dict[str, str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        form = dict(x.split("=", 1) for x in request.content.decode().split("&"))
        seen.append((request.url.path, form))
        assert request.headers["authorization"].startswith("Basic ")
        if request.url.path.endswith("/VerificationCheck"):
            return httpx.Response(200, json={"status": "approved" if form["Code"] == "424242" else "pending"})
        return httpx.Response(201, json={"status": "pending"})

    settings = Settings(
        sms_otp_provider="twilio",
        twilio_account_sid="AC_test",
        twilio_auth_token=SecretStr("tok"),
        twilio_verify_service_sid="VA_test",
    )
    assert settings.effective_sms_provider == "twilio"
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        adapter = TwilioVerifyAdapter(settings, client=http)
        await adapter.send(PHONE, None)
        assert await adapter.check(PHONE, "424242") is True
        assert await adapter.check(PHONE, "000000") is False
    assert seen[0][0] == "/v2/Services/VA_test/Verifications"
    assert seen[0][1]["Channel"] == "sms"
    assert seen[1][0] == "/v2/Services/VA_test/VerificationCheck"
