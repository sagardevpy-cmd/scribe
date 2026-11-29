from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from app import migrate
from tests.conftest import ApiClient, superuser_sql


async def test_get_sets_readable_csrf_cookie(client: ApiClient) -> None:
    r = await client.http.get("/api/config")
    cookie = r.headers["set-cookie"]
    assert cookie.startswith("ts_csrf=") and "httponly" not in cookie.lower()


async def test_mutation_without_csrf_header_rejected(client: ApiClient) -> None:
    await client.ensure_csrf()
    r = await client.post("/api/auth/otp/request", {"phone": "+919812345678"}, csrf=False)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "csrf_failed"
    assert superuser_sql("SELECT count(*) FROM otp_challenge")[0][0] == 0


async def test_mutation_with_mismatched_token_rejected(client: ApiClient) -> None:
    await client.ensure_csrf()
    r = await client.post("/api/auth/otp/request", {"phone": "+919812345678"}, headers={"X-CSRF-Token": "forged"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "csrf_failed"


async def test_mutation_without_cookie_rejected(client: ApiClient) -> None:
    r = await client.post("/api/auth/otp/request", {"phone": "+919812345678"}, headers={"X-CSRF-Token": "x" * 43})
    assert r.status_code == 403


async def test_cross_origin_rejected_same_origin_allowed(client: ApiClient) -> None:
    await client.ensure_csrf()
    bad = await client.post(
        "/api/auth/otp/request", {"phone": "+919812345678"}, headers={"Origin": "https://evil.example"}
    )
    assert bad.status_code == 403 and bad.json()["error"]["code"] == "csrf_failed"
    good = await client.post(
        "/api/auth/otp/request", {"phone": "+919812345678"}, headers={"Origin": "http://localhost:8000"}
    )
    assert good.status_code == 202
    host_match = await client.post(
        "/api/auth/otp/request", {"phone": "+919812345679"}, headers={"Origin": "http://testserver"}
    )
    assert host_match.status_code == 202


async def test_csrf_applies_to_authenticated_workspace_mutations(owner: ApiClient) -> None:
    r = await owner.post("/api/parties/drafts", {"display_name": "X", "roles": ["farmer"]}, csrf=False)
    assert r.status_code == 403


async def test_health_config_and_error_envelope(client: ApiClient) -> None:
    assert (await client.get("/api/health")).json() == {"status": "ok"}
    cfg = (await client.get("/api/config")).json()
    assert cfg["sample_mode_available"] is True
    assert set(cfg["providers"]) == {"sms", "speech", "model", "whatsapp"}
    assert cfg["providers"]["speech"] == {"configured": False}
    assert "secret" not in str(cfg).lower()
    r = await client.get("/api/does-not-exist")
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"


async def test_ready_reports_migration_and_worker(client: ApiClient, app: Any) -> None:
    from app.worker import Worker

    r = await client.get("/api/ready")
    body = r.json()
    assert r.status_code == 200 and body["status"] == "ready"
    assert body["database"] is True and body["migrations"] == migrate.head_revision()
    assert body["worker"] == {"last_heartbeat_at": None, "healthy": False}
    await Worker(app.state.engine, app.state.settings, worker_id="t1").heartbeat()
    body = (await client.get("/api/ready")).json()
    assert body["worker"]["healthy"] is True and body["worker"]["last_heartbeat_at"].endswith("Z")
    superuser_sql("UPDATE worker_heartbeat SET last_heartbeat_at = now() - interval '5 minutes'")
    assert (await client.get("/api/ready")).json()["worker"]["healthy"] is False


async def test_ready_503_when_database_unreachable(
    app_factory: Callable[..., Any], client_factory: Callable[..., ApiClient]
) -> None:
    app = app_factory(database_url="postgresql://scribe_app:wrong@127.0.0.1:1/scribe")
    r = await client_factory(app).get("/api/ready")
    assert r.status_code == 503
    assert r.json()["status"] == "not_ready" and r.json()["database"] is False


async def test_spa_served_with_history_fallback(
    tmp_path: Path, app_factory: Callable[..., Any], client_factory: Callable[..., ApiClient]
) -> None:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>TradeScribe</title>")
    (dist / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path / "secret.txt").write_text("nope")
    c = client_factory(app_factory(frontend_dist=dist))
    root = await c.get("/")
    assert root.status_code == 200 and "TradeScribe" in root.text
    deep = await c.get("/lots/123")
    assert deep.status_code == 200 and "TradeScribe" in deep.text
    asset = await c.get("/assets/app.js")
    assert asset.text == "console.log(1)"
    traversal = await c.get("/..%2Fsecret.txt")
    assert "nope" not in traversal.text
    for path in ("/api/nope", "/webhooks/whatsapp", "/api"):
        r = await c.get(path)
        assert r.status_code == 404, path
        assert r.headers["content-type"].startswith("application/json")
