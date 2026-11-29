"""D38 email + password sign-up / log-in, phone OTP switched off by default, invites bound to email."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from pydantic import SecretStr

from app.config import Settings
from app.passwords import Argon2Passwords, normalize_email, password_problem
from tests.conftest import ApiClient, superuser_sql

EMAIL = "ravi@example.com"
PASSWORD = "correct horse battery"


@pytest.fixture
def app(app_factory: Callable[..., Any]) -> Any:
    return app_factory(phone_otp_enabled=False)


async def _signup(c: ApiClient, email: str = EMAIL, password: str = PASSWORD, **extra: Any) -> Any:
    return await c.post("/api/auth/signup", {"email": email, "password": password, **extra}, ws=False)


async def _login(c: ApiClient, email: str = EMAIL, password: str = PASSWORD) -> Any:
    return await c.post("/api/auth/login", {"email": email, "password": password}, ws=False)


async def test_signup_sets_session_and_me(client: ApiClient) -> None:
    r = await _signup(client, email="  Ravi@Example.COM ", display_name="Ravi")
    assert r.status_code == 201, r.text
    me = r.json()
    assert me["user"]["email"] == EMAIL
    assert me["user"]["display_name"] == "Ravi"
    assert me["user"]["phone_masked"] is None and me["user"]["is_sample"] is False
    assert me["memberships"] == []
    cookie = r.headers["set-cookie"]
    assert "ts_session=" in cookie and "HttpOnly" in cookie
    assert (await client.get("/api/auth/me")).json()["user"]["id"] == me["user"]["id"]
    stored = superuser_sql("SELECT email, password_hash, password_changed_at FROM app_user")
    assert stored[0][0] == EMAIL and stored[0][1].startswith("$argon2id$") and PASSWORD not in stored[0][1]
    assert stored[0][2] is not None
    assert (await client.create_workspace())["business_name"] == "Sharma Traders"


async def test_duplicate_email_conflicts(client_factory: Callable[..., ApiClient]) -> None:
    assert (await _signup(client_factory())).status_code == 201
    r = await _signup(client_factory(), email="RAVI@example.com", password="another password")
    assert r.status_code == 409 and r.json()["error"]["code"] == "email_taken"
    assert superuser_sql("SELECT count(*) FROM app_user") == [(1,)]


async def test_login_success_and_logout(client_factory: Callable[..., ApiClient]) -> None:
    first = client_factory()
    user_id = (await _signup(first)).json()["user"]["id"]
    c = client_factory()
    r = await _login(c, email=" RAVI@example.com")
    assert r.status_code == 200, r.text
    assert r.json()["user"]["id"] == user_id and r.json()["user"]["email"] == EMAIL
    assert (await c.get("/api/auth/me")).status_code == 200
    assert (await c.post("/api/auth/logout", ws=False)).status_code == 204
    assert (await c.get("/api/auth/me")).status_code == 401
    assert (await first.get("/api/auth/me")).status_code == 200


async def test_wrong_password_and_unknown_email_are_identical(client_factory: Callable[..., ApiClient]) -> None:
    await _signup(client_factory())
    wrong = await _login(client_factory(), password="not the password")
    unknown = await _login(client_factory(), email="nobody@example.com")
    malformed = await _login(client_factory(), email="not-an-email")
    for r in (wrong, unknown, malformed):
        assert r.status_code == 401
        assert r.json() == wrong.json()
        assert "ts_session" not in r.headers.get("set-cookie", "")
    assert wrong.json()["error"]["code"] == "invalid_credentials"


async def test_unknown_email_still_runs_a_hash_verification() -> None:
    hasher = Argon2Passwords(time_cost=1, memory_cost=1024, parallelism=1)
    real = hasher._ph
    calls: list[str] = []

    class Spy:
        def verify(self, h: str, p: str) -> bool:
            calls.append(h)
            return real.verify(h, p)

    hasher.__dict__["_ph"] = Spy()
    hasher.__dict__["_dummy"] = real.hash("dummy-password-for-timing-equalisation")
    assert await hasher.verify(None, "dummy-password-for-timing-equalisation") is False
    assert calls and calls[0].startswith("$argon2id$")


async def test_login_rate_limited_after_failures(client_factory: Callable[..., ApiClient]) -> None:
    await _signup(client_factory())
    c = client_factory()
    for _ in range(10):
        assert (await _login(c, password="wrong password")).status_code == 401
    r = await _login(c)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
    assert int(r.headers["Retry-After"]) > 0
    other_ip = client_factory(ip="203.0.113.77")
    assert (await _login(other_ip)).status_code == 200, "the limit is per email and IP"


async def test_signup_rate_limited_per_ip(
    app_factory: Callable[..., Any], client_factory: Callable[..., ApiClient]
) -> None:
    app = app_factory(phone_otp_enabled=False, signup_ip_hourly_limit=2)
    c = client_factory(app)
    assert (await _signup(c, email="a@example.com")).status_code == 201
    assert (await _signup(c, email="b@example.com")).status_code == 201
    r = await _signup(c, email="c@example.com")
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"email": EMAIL, "password": "short"}, "password"),
        ({"email": EMAIL, "password": "x" * 129}, "password"),
        ({"email": EMAIL, "password": " " * 12}, "password"),
        ({"email": EMAIL, "password": EMAIL.upper()}, "password"),
        ({"email": "not an email", "password": PASSWORD}, "email"),
        ({"email": "a@b", "password": PASSWORD}, "email"),
        ({"password": PASSWORD}, "email"),
        ({"email": EMAIL, "password": PASSWORD, "display_name": ""}, "display_name"),
    ],
)
async def test_signup_policy_422(client: ApiClient, body: dict[str, Any], field: str) -> None:
    r = await client.post("/api/auth/signup", body, ws=False)
    assert r.status_code == 422, r.text
    assert field in r.json()["error"]["details"]["fields"]
    assert superuser_sql("SELECT count(*) FROM app_user") == [(0,)]


def test_policy_helpers() -> None:
    assert normalize_email(" A.B+tag@Sub.Example.ORG ") == "a.b+tag@sub.example.org"
    assert normalize_email("no-at-sign") is None and normalize_email(None) is None
    assert password_problem("x" * 8, EMAIL) is None and password_problem("x" * 128, EMAIL) is None
    assert password_problem("x" * 7, EMAIL) and password_problem(EMAIL, EMAIL)


async def test_password_change_revokes_other_sessions(client_factory: Callable[..., ApiClient]) -> None:
    a, b = client_factory(), client_factory()
    await _signup(a)
    await _login(b)
    r = await a.post(
        "/api/auth/password", {"current_password": "wrong one!", "new_password": "brand new secret"}, ws=False
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_current_password"
    r = await a.post("/api/auth/password", {"current_password": PASSWORD, "new_password": "short"}, ws=False)
    assert r.status_code == 422 and "new_password" in r.json()["error"]["details"]["fields"]
    r = await a.post("/api/auth/password", {"current_password": PASSWORD, "new_password": "brand new secret"}, ws=False)
    assert r.status_code == 204
    assert (await a.get("/api/auth/me")).status_code == 200
    assert (await b.get("/api/auth/me")).status_code == 401
    assert (await _login(client_factory())).status_code == 401
    assert (await _login(client_factory(), password="brand new secret")).status_code == 200


async def test_password_change_requires_password_account(client_factory: Callable[..., ApiClient]) -> None:
    sample = client_factory()
    await sample.post("/api/sample/session", ws=False)
    r = await sample.post("/api/auth/password", {"current_password": "x" * 8, "new_password": "y" * 8}, ws=False)
    assert r.status_code == 403
    assert (await client_factory().post("/api/auth/password", {}, ws=False)).status_code == 401


async def test_csrf_enforced_on_signup_and_login(client: ApiClient) -> None:
    r = await client.post("/api/auth/signup", {"email": EMAIL, "password": PASSWORD}, ws=False, csrf=False)
    assert r.status_code == 403 and r.json()["error"]["code"] == "csrf_failed"
    r = await client.post("/api/auth/login", {"email": EMAIL, "password": PASSWORD}, ws=False, csrf=False)
    assert r.status_code == 403
    r = await client.post(
        "/api/auth/signup",
        {"email": EMAIL, "password": PASSWORD},
        ws=False,
        headers={"Origin": "https://evil.example"},
    )
    assert r.status_code == 403
    assert superuser_sql("SELECT count(*) FROM app_user") == [(0,)]


async def test_production_password_session_cookie_is_secure(
    app_factory: Callable[..., Any], client_factory: Callable[..., ApiClient]
) -> None:
    app = app_factory(
        app_env="production", app_secret=SecretStr("s" * 48), sms_otp_provider="", phone_otp_enabled=False
    )
    c = client_factory(app, base_url="https://testserver")
    r = await _signup(c)
    assert r.status_code == 201
    cookie = r.headers["set-cookie"].lower()
    assert "ts_session=" in cookie and "secure" in cookie and "httponly" in cookie and "samesite=lax" in cookie
    r = await _login(client_factory(app, base_url="https://testserver"))
    assert r.status_code == 200 and "secure" in r.headers["set-cookie"].lower()


async def test_rehash_on_login_when_params_change(app: Any, client_factory: Callable[..., ApiClient]) -> None:
    app.state.passwords = Argon2Passwords(time_cost=1, memory_cost=8192, parallelism=1)
    await _signup(client_factory())
    old = superuser_sql("SELECT password_hash FROM app_user")[0][0]
    assert "m=8192" in old
    app.state.passwords = Argon2Passwords()
    assert (await _login(client_factory())).status_code == 200
    new = superuser_sql("SELECT password_hash FROM app_user")[0][0]
    assert new != old and "m=65536" in new
    assert (await _login(client_factory())).status_code == 200


def test_phone_otp_off_by_default() -> None:
    assert Settings().phone_otp_enabled is False


async def test_otp_routes_404_and_config_reports_password(client: ApiClient) -> None:
    r = await client.post("/api/auth/otp/request", {"phone": "+919812345678"}, ws=False)
    assert r.status_code == 404
    r = await client.post("/api/auth/otp/verify", {"challenge_id": "x", "code": "123456"}, ws=False)
    assert r.status_code == 404
    assert superuser_sql("SELECT count(*) FROM otp_challenge") == [(0,)]
    cfg = (await client.get("/api/config")).json()
    assert cfg["auth"] == {"methods": ["password"]}
    assert cfg["providers"]["sms"]["configured"] is False and cfg["providers"]["sms"]["provider"] is None


async def test_otp_routes_work_with_flag_on(
    app_factory: Callable[..., Any], client_factory: Callable[..., ApiClient]
) -> None:
    c = client_factory(app_factory(phone_otp_enabled=True))
    me = await c.login("+919812345678")
    assert me["user"]["phone_masked"] == "+91******5678" and me["user"]["email"] is None
    assert (await c.get("/api/config")).json()["auth"] == {"methods": ["password", "phone_otp"]}


async def _owner_with_workspace(client_factory: Callable[..., ApiClient]) -> ApiClient:
    owner = client_factory()
    assert (await _signup(owner, email="owner@example.com")).status_code == 201
    await owner.create_workspace()
    return owner


async def test_email_invite_accepted_only_by_intended_email(client_factory: Callable[..., ApiClient]) -> None:
    owner = await _owner_with_workspace(client_factory)
    r = await owner.post("/api/invites", {"email": " Staff@Example.com ", "role_preset": "sales"})
    assert r.status_code == 201, r.text
    token = r.json()["token"]
    assert superuser_sql("SELECT intended_email, intended_phone FROM invite") == [("staff@example.com", None)]

    stranger = client_factory()
    await _signup(stranger, email="stranger@example.com")
    assert (await stranger.post(f"/api/invites/{token}/accept", ws=False)).status_code == 404
    sample = client_factory()
    await sample.post("/api/sample/session", ws=False)
    assert (await sample.post(f"/api/invites/{token}/accept", ws=False)).status_code == 404

    staff = client_factory()
    await _signup(staff, email="STAFF@example.com")
    r = await staff.post(f"/api/invites/{token}/accept", ws=False)
    assert r.status_code == 200, r.text
    membership = r.json()["memberships"][0]
    assert membership["workspace_id"] == owner.ws and membership["role_preset"] == "sales"
    assert (await staff.post(f"/api/invites/{token}/accept", ws=False)).status_code == 404

    items = (await owner.get(f"/api/workspaces/{owner.ws}/memberships")).json()["items"]
    masked = sorted(i["user"]["email_masked"] for i in items)
    assert masked == ["o***@example.com", "s***@example.com"]


async def test_invite_input_rules(client_factory: Callable[..., ApiClient]) -> None:
    owner = await _owner_with_workspace(client_factory)
    r = await owner.post("/api/invites", {"phone": "+919800000002", "role_preset": "sales"})
    assert r.status_code == 422 and "email" in r.json()["error"]["details"]["fields"]
    r = await owner.post("/api/invites", {"email": "bad", "role_preset": "sales"})
    assert r.status_code == 422
    r = await owner.post("/api/invites", {"email": "a@example.com", "phone": "+919800000002", "role_preset": "sales"})
    assert r.status_code == 422
    assert superuser_sql("SELECT count(*) FROM invite") == [(0,)]


async def test_invite_contact_check_constraint(client_factory: Callable[..., ApiClient]) -> None:
    owner = await _owner_with_workspace(client_factory)
    user_id = superuser_sql("SELECT id FROM app_user")[0][0]
    with pytest.raises(Exception, match="invite_has_contact"):
        superuser_sql(
            "INSERT INTO invite (workspace_id, id, role_preset, token_hash, expires_at, created_by) "
            "VALUES (%s, gen_random_uuid(), 'sales', 'h', now() + interval '1 day', %s)",
            (owner.ws, user_id),
        )


async def test_sample_session_cannot_reach_real_data_via_email_auth(
    client_factory: Callable[..., ApiClient],
) -> None:
    owner = await _owner_with_workspace(client_factory)
    sample = client_factory()
    sample_me = (await sample.post("/api/sample/session", ws=False)).json()
    sample_user = sample_me["user"]["id"]
    assert sample_me["user"]["email"] is None

    r = await _login(sample, email="owner@example.com", password="wrong password")
    assert r.status_code == 401
    assert (await sample.get(f"/api/workspaces/{owner.ws}")).status_code == 404

    with pytest.raises(Exception, match="app_user_sample_no_email"):
        superuser_sql("UPDATE app_user SET email = 'sample@example.com' WHERE id = %s", (sample_user,))

    r = await _signup(sample, email="fresh@example.com")
    assert r.status_code == 201
    fresh = r.json()
    assert fresh["user"]["id"] != sample_user and fresh["user"]["is_sample"] is False
    assert fresh["memberships"] == [], "sample workspaces never follow the user into a real account"
    assert superuser_sql(
        "SELECT count(*) FROM web_session WHERE user_id = %s AND revoked_at IS NULL", (sample_user,)
    ) == [(0,)]
    assert (await sample.get(f"/api/workspaces/{owner.ws}")).status_code == 404
