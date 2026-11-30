"""Slice 5 release glue: single migration head, in-process worker, postgres artifact backend, container start args."""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from collections.abc import Callable
from typing import Any

import psycopg
import pytest

from app import migrate
from app.artifacts import LocalArtifactStore, build_artifact_store
from app.artifacts_pg import MAX_PG_ARTIFACT_BYTES, PostgresArtifactStore
from app.db import scoped_transaction
from app.errors import AppError
from app.release import serve
from tests.conftest import APP_URL, ApiClient, superuser_sql


def test_migration_chain_has_one_head() -> None:
    head = migrate.head_revision()
    assert head and "," not in head, f"migration chain must end in one head, got {head}"
    assert superuser_sql("SELECT version_num FROM alembic_version") == [(head,)]


def test_artifact_blob_has_forced_rls_and_insert_only_grants() -> None:
    assert superuser_sql(
        "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = 'artifact_blob'"
    ) == [(True, True)]
    privs = {
        r[0]
        for r in superuser_sql(
            "SELECT privilege_type FROM information_schema.role_table_grants "
            "WHERE grantee = 'scribe_app' AND table_name = 'artifact_blob'"
        )
    }
    assert privs == {"SELECT", "INSERT"}


def test_store_selection_follows_config(app_factory: Callable[..., Any]) -> None:
    assert isinstance(app_factory(artifact_backend="local").state.artifacts, LocalArtifactStore)
    pg_app = app_factory(artifact_backend="postgres")
    assert isinstance(pg_app.state.artifacts, PostgresArtifactStore)
    assert isinstance(build_artifact_store(pg_app.state.settings), PostgresArtifactStore)


async def test_postgres_artifacts_roundtrip_scoped_and_bounded(
    app_factory: Callable[..., Any], client_factory: Callable[..., ApiClient]
) -> None:
    app = app_factory(artifact_backend="postgres")
    store = app.state.artifacts
    c = client_factory(app)
    await c.login("+919812345678")
    await c.create_workspace()
    ws = uuid.UUID(c.ws)
    payload = b"\x00voice\xffbytes" * 1000
    async with scoped_transaction(app.state.engine, workspace_id=ws, user_id=None) as conn:
        art = await store.put(conn, ws, payload, "audio/ogg")
    assert art["storage_path"] == f"pg:{ws}/{art['id']}"
    assert not (app.state.settings.artifact_root / str(ws)).exists(), "postgres backend must not touch the disk"
    row = superuser_sql(
        "SELECT a.storage_backend, b.size_bytes, encode(sha256(b.content), 'hex') FROM artifact a "
        "JOIN artifact_blob b ON b.workspace_id = a.workspace_id AND b.artifact_id = a.id WHERE a.id = %s",
        (art["id"],),
    )
    assert row == [("postgres", len(payload), hashlib.sha256(payload).hexdigest())]

    async with scoped_transaction(app.state.engine, workspace_id=ws, user_id=None) as conn:
        meta, data = await store.get(conn, art["id"])
        assert await store.exists(conn, art["id"])
        assert not await store.exists(conn, uuid.uuid4())
    assert data == payload and meta["sha256"] == art["sha256"]

    other = client_factory(app)
    await other.login("+919800000123")
    other_ws = uuid.UUID((await other.create_workspace("Other"))["id"])
    async with scoped_transaction(app.state.engine, workspace_id=other_ws, user_id=None) as conn:
        assert not await store.exists(conn, art["id"])
        with pytest.raises(AppError) as exc:
            await store.get(conn, art["id"])
    assert exc.value.status == 404

    async with scoped_transaction(app.state.engine, workspace_id=ws, user_id=None) as conn:
        with pytest.raises(ValueError):
            await store.put(conn, ws, b"x" * (MAX_PG_ARTIFACT_BYTES + 1), "application/octet-stream")

    with psycopg.connect(APP_URL) as conn:
        conn.execute("SELECT set_config('app.workspace_id', %s, true)", (str(ws),))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE artifact_blob SET content = 'x' WHERE artifact_id = %s", (art["id"],))
        conn.rollback()
        conn.execute("SELECT set_config('app.workspace_id', %s, true)", (str(other_ws),))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                "INSERT INTO artifact_blob (workspace_id, artifact_id, sha256, size_bytes, content) "
                "VALUES (%s, %s, %s, 1, 'x')",
                (str(ws), str(art["id"]), "0" * 64),
            )


async def test_in_process_worker_runs_jobs_and_stops_cleanly(app_factory: Callable[..., Any]) -> None:
    app = app_factory(run_worker_in_process=True, worker_heartbeat_seconds=0.2, worker_poll_seconds=0.05)
    job_id = uuid.uuid4()
    superuser_sql("INSERT INTO job (id, kind) VALUES (%s, 'noop')", (job_id,))
    async with app.router.lifespan_context(app):
        worker = app.state.in_process_worker
        assert worker is not None and not worker.task.done()
        for _ in range(100):
            if superuser_sql("SELECT state FROM job WHERE id = %s", (job_id,)) == [("done",)]:
                break
            await asyncio.sleep(0.05)
        assert superuser_sql("SELECT state, leased_by FROM job WHERE id = %s", (job_id,)) == [
            ("done", worker.worker.worker_id)
        ]
        beat = superuser_sql(
            "SELECT stopped_at IS NULL FROM worker_heartbeat WHERE worker_id = %s", (worker.worker.worker_id,)
        )
        assert beat == [(True,)]
    assert worker.task.done() and not worker.task.cancelled()
    assert superuser_sql(
        "SELECT stopped_at IS NOT NULL FROM worker_heartbeat WHERE worker_id = %s", (worker.worker.worker_id,)
    ) == [(True,)]


def test_in_process_worker_off_by_default(app: Any) -> None:
    assert app.state.settings.run_worker_in_process is False


async def test_default_lifespan_starts_no_worker(app: Any) -> None:
    async with app.router.lifespan_context(app):
        assert app.state.in_process_worker is None
    assert superuser_sql("SELECT count(*) FROM worker_heartbeat") == [(0,)]


def test_serve_port_and_proxy_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PORT", raising=False)
    monkeypatch.delenv("TRUST_PROXY_HEADERS", raising=False)
    assert serve.uvicorn_args() == [
        "uvicorn",
        "app.main:app",
        "--host",
        "0.0.0.0",  # noqa: S104
        "--port",
        "8000",
        "--no-proxy-headers",
    ]
    monkeypatch.setenv("PORT", "10000")
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    args = serve.uvicorn_args()
    assert args[args.index("--port") + 1] == "10000"
    assert "--forwarded-allow-ips" not in args and args[-1] == "--no-proxy-headers"
    monkeypatch.setenv("PORT", "0")
    with pytest.raises(ValueError):
        serve.listen_port()


def test_serve_runs_migrations_first_and_refuses_on_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    monkeypatch.setenv("RUN_MIGRATIONS_ON_START", "true")
    monkeypatch.setattr(migrate, "main", lambda: calls.append("migrate") or 1)
    monkeypatch.setattr(serve.os, "execvp", lambda *a: calls.append("exec"))
    assert serve.main() == 1 and calls == ["migrate"]
    calls.clear()
    monkeypatch.setattr(migrate, "main", lambda: calls.append("migrate") or 0)
    serve.main()
    assert calls == ["migrate", "exec"]
    calls.clear()
    monkeypatch.delenv("RUN_MIGRATIONS_ON_START")
    serve.main()
    assert calls == ["exec"]


def test_client_ip_ignores_spoofed_leftmost_forwarded_for() -> None:
    from types import SimpleNamespace

    from app.config import Settings
    from app.deps import client_ip

    def req(xff: str, hops: int = 1) -> SimpleNamespace:
        settings = Settings(trust_proxy_headers=True, trusted_proxy_hops=hops)
        return SimpleNamespace(
            app=SimpleNamespace(state=SimpleNamespace(settings=settings)),
            headers={"x-forwarded-for": xff},
            client=SimpleNamespace(host="10.0.0.1"),
        )

    assert client_ip(req("1.2.3.4, 203.0.113.9")) == "203.0.113.9"
    assert client_ip(req("6.6.6.6, 7.7.7.7, 203.0.113.9")) == "203.0.113.9"
    assert client_ip(req("203.0.113.9, 198.51.100.2", hops=2)) == "203.0.113.9"
    assert client_ip(req("203.0.113.9")) == "203.0.113.9"


def test_empty_env_values_keep_defaults_and_waba_alias(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import Settings

    monkeypatch.setenv("GEMINI_MODEL", "")
    monkeypatch.setenv("WHATSAPP_GRAPH_VERSION", "")
    monkeypatch.setenv("WHATSAPP_BUSINESS_ACCOUNT_ID", "123456")
    s = Settings()
    assert s.gemini_model and s.whatsapp_graph_version
    assert s.whatsapp_waba_id == "123456"


async def test_secondary_deployment_redirects_to_the_canonical_url(app_factory: Callable[..., Any]) -> None:
    """D43: the old service forwards visitors to the primary one; its own health check still answers locally."""
    import httpx

    app = app_factory(canonical_url="https://primary.example.com/")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://old.example.com") as c:
        page = await c.get("/w/abc/assistant?x=1")
        assert page.status_code == 308
        assert page.headers["location"] == "https://primary.example.com/w/abc/assistant?x=1"
        api = await c.post("/api/messages/text", json={})
        assert api.status_code == 308
        assert (await c.get("/api/health")).status_code == 200
