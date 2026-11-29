from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest
from pydantic import SecretStr

from app import migrate
from app.config import Settings
from app.main import create_app
from app.sms import TestSmsAdapter

SUPER_URL = os.environ.get("TEST_DATABASE_URL", "")
MIGRATION_URL = os.environ.get("TEST_DATABASE_MIGRATION_URL", "")
APP_URL = os.environ.get("TEST_DATABASE_URL_APP", "")

CHARGES: dict[str, Any] = {
    "commission": {"payer": "farmer", "farmer_percent": "6", "buyer_percent": "0"},
    "labour": {"basis": "per_unit", "payer": "farmer", "rate_rupees": "5.00", "unit": "crate"},
    "transport": {"basis": "per_lot_confirmed", "payer": "farmer"},
}


def pytest_sessionstart(session: pytest.Session) -> None:
    missing = [
        n
        for n in ("TEST_DATABASE_URL", "TEST_DATABASE_MIGRATION_URL", "TEST_DATABASE_URL_APP")
        if not os.environ.get(n)
    ]
    if missing:
        pytest.exit(
            f'missing {", ".join(missing)}; run: eval "$(../scripts/test-db.sh url)" (tests need real PostgreSQL)',
            returncode=2,
        )


def _reset_schema() -> None:
    with psycopg.connect(SUPER_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS adk CASCADE")
        conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
        conn.execute("CREATE SCHEMA public AUTHORIZATION scribe_owner")
        conn.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
        conn.execute("GRANT USAGE ON SCHEMA public TO scribe_app")


@pytest.fixture(scope="session")
def database() -> list[str]:
    _reset_schema()
    assert migrate.run(MIGRATION_URL, "scribe_app") == migrate.head_revision()
    assert migrate.run(MIGRATION_URL, "scribe_app") == migrate.head_revision()
    with psycopg.connect(SUPER_URL) as conn:
        rows = conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
        ).fetchall()
    return [r[0] for r in rows]


@pytest.fixture(autouse=True)
def clean_db(database: list[str]) -> None:
    with psycopg.connect(SUPER_URL, autocommit=True) as conn:
        conn.execute("TRUNCATE " + ", ".join(database) + " RESTART IDENTITY CASCADE")
    TestSmsAdapter.reset()


def superuser_sql(sql: str, params: Any = None) -> list[tuple]:
    with psycopg.connect(SUPER_URL, autocommit=True) as conn:
        cur = conn.execute(sql, params)
        return cur.fetchall() if cur.description else []


def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "app_env": "test",
        "app_base_url": "http://localhost:8000",
        "app_secret": SecretStr("test-secret-" + "x" * 40),
        "database_url": APP_URL,
        "database_migration_url": MIGRATION_URL,
        "sms_otp_provider": "test",
        # Most suites sign in through the OTP helper; tests of the D38 default pass phone_otp_enabled=False.
        "phone_otp_enabled": True,
        "artifact_root": tmp_path / "artifacts",
        "frontend_dist": tmp_path / "no-frontend",
        "whatsapp_enabled": True,
    }
    base.update(overrides)
    return Settings(**base)


class ApiClient:
    def __init__(self, app: Any, *, ip: str = "203.0.113.10", base_url: str = "http://testserver"):
        self.app = app
        transport = httpx.ASGITransport(app=app, client=(ip, 51000))
        self.http = httpx.AsyncClient(transport=transport, base_url=base_url)
        self.ws: str | None = None

    async def aclose(self) -> None:
        await self.http.aclose()

    async def ensure_csrf(self) -> str:
        if "ts_csrf" not in self.http.cookies:
            r = await self.http.get("/api/health")
            assert r.status_code == 200
        return self.http.cookies["ts_csrf"]

    async def request(
        self,
        method: str,
        url: str,
        *,
        json: Any = None,
        ws: str | bool | None = True,
        headers: dict[str, str] | None = None,
        csrf: bool = True,
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        h = dict(headers or {})
        workspace = self.ws if ws is True else (ws or None)
        if workspace:
            h["X-Workspace-Id"] = str(workspace)
        if method.upper() != "GET" and csrf:
            h.setdefault("X-CSRF-Token", await self.ensure_csrf())
        return await self.http.request(method, url, json=json, headers=h, params=params)

    async def get(self, url: str, **kw: Any) -> httpx.Response:
        return await self.request("GET", url, **kw)

    async def post(self, url: str, json: Any = None, **kw: Any) -> httpx.Response:
        return await self.request("POST", url, json=json, **kw)

    async def patch(self, url: str, json: Any = None, **kw: Any) -> httpx.Response:
        return await self.request("PATCH", url, json=json, **kw)

    async def login(self, phone: str) -> dict[str, Any]:
        r = await self.post("/api/auth/otp/request", {"phone": phone})
        assert r.status_code == 202, r.text
        code = TestSmsAdapter.last_code(phone)
        r = await self.post("/api/auth/otp/verify", {"challenge_id": r.json()["challenge_id"], "code": code})
        assert r.status_code == 200, r.text
        return r.json()

    async def create_workspace(self, name: str = "Sharma Traders", charges: dict | None = None) -> dict[str, Any]:
        body = {
            "business_name": name,
            "mandi_city": "Azadpur, Delhi",
            "shop_ref": None,
            "configuration": "commission_agent",
            "preferred_language": "hi",
            "day_close_reminder_time": "20:00",
            "charges": charges or CHARGES,
        }
        r = await self.post("/api/workspaces", body, ws=False)
        assert r.status_code == 201, r.text
        self.ws = r.json()["id"]
        return r.json()

    async def confirm(self, draft: dict[str, Any], key: str | None = None, **kw: Any) -> httpx.Response:
        return await self.post(
            f"/api/drafts/{draft['id']}/confirm",
            {
                "revision": draft["revision"],
                "preview_hash": draft["preview_hash"],
                "idempotency_key": key or f"key-{uuid.uuid4()}",
            },
            **kw,
        )

    async def create_party(self, display_name: str, roles: list[str] | None = None, **fields: Any) -> dict[str, Any]:
        r = await self.post(
            "/api/parties/drafts", {"display_name": display_name, "roles": roles or ["farmer"], **fields}
        )
        assert r.status_code == 201, r.text
        draft = r.json()
        assert draft["can_confirm"], draft
        r = await self.confirm(draft)
        assert r.status_code == 200, r.text
        return r.json()["receipt"]["result"]["party"]

    async def lot_draft(self, farmer_id: str, **fields: Any) -> httpx.Response:
        body = {
            "farmer_id": farmer_id,
            "crop": "Tomato",
            "quantity": "40",
            "unit": "crate",
            "advance_context": {"kind": "none"},
            "transport_paise": "0",
        }
        body.update(fields)
        return await self.post("/api/lots/drafts", body)

    async def create_lot(self, farmer_id: str, **fields: Any) -> dict[str, Any]:
        r = await self.lot_draft(farmer_id, **fields)
        assert r.status_code == 201, r.text
        r = await self.confirm(r.json())
        assert r.status_code == 200, r.text
        return r.json()["receipt"]["result"]["lot"]


AppFactory = Callable[..., Any]


@pytest.fixture
async def app_factory(tmp_path: Path) -> AsyncIterator[AppFactory]:
    apps: list[Any] = []

    def factory(**overrides: Any) -> Any:
        app = create_app(make_settings(tmp_path, **overrides))
        apps.append(app)
        return app

    yield factory
    for app in apps:
        await app.state.engine.dispose()


@pytest.fixture
def app(app_factory: AppFactory) -> Any:
    return app_factory()


ClientFactory = Callable[..., Awaitable[ApiClient]]


@pytest.fixture
async def client_factory(app: Any) -> AsyncIterator[Callable[..., ApiClient]]:
    clients: list[ApiClient] = []

    def factory(target_app: Any = None, **kw: Any) -> ApiClient:
        c = ApiClient(target_app or app, **kw)
        clients.append(c)
        return c

    yield factory
    for c in clients:
        await c.aclose()


@pytest.fixture
async def client(client_factory: Callable[..., ApiClient]) -> ApiClient:
    return client_factory()


@pytest.fixture
async def owner(client_factory: Callable[..., ApiClient]) -> ApiClient:
    c = client_factory()
    await c.login("+919812345678")
    await c.create_workspace()
    return c


@pytest.fixture
async def farmer(owner: ApiClient) -> dict[str, Any]:
    return await owner.create_party("Ramesh", ["farmer"], locality="Baldi", original_script_name="रमेश")


async def app_connection(workspace_id: str | None = None, user_id: str | None = None) -> psycopg.AsyncConnection:
    conn = await psycopg.AsyncConnection.connect(APP_URL)
    if workspace_id or user_id:
        await conn.execute(
            "SELECT set_config('app.workspace_id', %s, true), set_config('app.user_id', %s, true)",
            (workspace_id or "", user_id or ""),
        )
    return conn
