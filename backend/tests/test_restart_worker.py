"""S1-10 restart durability plus worker/migrate entry points run as real processes."""

from __future__ import annotations

import asyncio
import os
import signal
import subprocess
import sys
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from app import migrate
from app.artifacts import LocalArtifactStore
from app.db import scoped_transaction
from app.errors import AppError
from app.worker import Worker, backoff
from tests.conftest import APP_URL, MIGRATION_URL, ApiClient, superuser_sql

BACKEND = Path(__file__).resolve().parents[1]


async def test_restart_preserves_records_sessions_and_artifacts(
    tmp_path: Path, app_factory: Callable[..., Any], client_factory: Callable[..., ApiClient]
) -> None:
    app1 = app_factory()
    c1 = client_factory(app1)
    await c1.login("+919812345678")
    await c1.create_workspace()
    farmer = await c1.create_party("Ramesh", ["farmer"], locality="Baldi")
    lot = await c1.create_lot(farmer["id"])
    store = LocalArtifactStore(app1.state.settings.artifact_root)
    async with scoped_transaction(app1.state.engine, workspace_id=uuid.UUID(c1.ws), user_id=None) as conn:
        art = await store.put(conn, uuid.UUID(c1.ws), b"voice-note-bytes", "audio/ogg")
    path = app1.state.settings.artifact_root / art["storage_path"]
    assert path.read_bytes() == b"voice-note-bytes"
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    session_cookie = c1.http.cookies["ts_session"]
    await app1.state.engine.dispose()

    app2 = app_factory()
    c2 = client_factory(app2)
    c2.http.cookies.set("ts_session", session_cookie)
    c2.ws = c1.ws
    assert (await c2.get("/api/auth/me")).status_code == 200
    again = (await c2.get(f"/api/lots/{lot['id']}")).json()
    assert again["available_quantity"] == "40" and again["arrivals"] == lot["arrivals"]
    store2 = LocalArtifactStore(app2.state.settings.artifact_root)
    async with scoped_transaction(app2.state.engine, workspace_id=uuid.UUID(c1.ws), user_id=None) as conn:
        row, data = await store2.get(conn, art["id"])
    assert data == b"voice-note-bytes" and row["size_bytes"] == len(data)

    other = client_factory(app2)
    await other.login("+919800000123")
    other_ws = (await other.create_workspace("Other"))["id"]
    async with scoped_transaction(app2.state.engine, workspace_id=uuid.UUID(other_ws), user_id=None) as conn:
        with pytest.raises(AppError) as exc:
            await store2.get(conn, art["id"])
    assert exc.value.status == 404


async def test_worker_heartbeat_leasing_and_backoff(app: Any) -> None:
    w1 = Worker(app.state.engine, app.state.settings, worker_id="w1")
    w2 = Worker(app.state.engine, app.state.settings, worker_id="w2")
    await w1.heartbeat()
    assert superuser_sql("SELECT worker_id FROM worker_heartbeat") == [("w1",)]
    for _ in range(4):
        superuser_sql("INSERT INTO job (id, kind) VALUES (gen_random_uuid(), 'noop')")
    claimed = await asyncio.gather(w1.claim(), w2.claim(), w1.claim(), w2.claim())
    ids = [j["id"] for j in claimed if j]
    assert len(ids) == 4 and len(set(ids)) == 4, "SKIP LOCKED must hand out distinct jobs"
    assert await w1.claim() is None
    for job in claimed:
        assert job is not None
        await (w1 if job["id"] in ids[::2] else w2).process(job)

    superuser_sql("INSERT INTO job (id, kind, max_attempts) VALUES (gen_random_uuid(), 'unknown_kind', 2)")
    assert await w1.run_once() is True
    state, attempts, err, delay = superuser_sql(
        "SELECT state, attempts, last_error, extract(epoch FROM next_attempt_at - now()) FROM job "
        "WHERE kind = 'unknown_kind'"
    )[0]
    assert state == "pending" and attempts == 1 and "unknown job kind" in err and float(delay) > 3
    superuser_sql("UPDATE job SET next_attempt_at = now() WHERE kind = 'unknown_kind'")
    assert await w1.run_once() is True
    assert superuser_sql("SELECT state, attempts FROM job WHERE kind = 'unknown_kind'") == [("dead", 2)]
    assert backoff(1).total_seconds() == 5 and backoff(20).total_seconds() == 3600


async def test_expired_lease_is_reclaimed(app: Any) -> None:
    superuser_sql("INSERT INTO job (id, kind) VALUES (gen_random_uuid(), 'noop')")
    crashed = Worker(app.state.engine, app.state.settings, worker_id="crashed")
    job = await crashed.claim()
    assert job is not None
    rescuer = Worker(app.state.engine, app.state.settings, worker_id="rescuer")
    assert await rescuer.claim() is None
    superuser_sql("UPDATE job SET lease_until = now() - interval '1 second'")
    reclaimed = await rescuer.claim()
    assert reclaimed is not None and reclaimed["id"] == job["id"] and reclaimed["attempts"] == 2
    await rescuer.process(reclaimed)
    assert superuser_sql("SELECT state, leased_by FROM job") == [("done", "rescuer")]


def _env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("APP_", "DATABASE_", "SMS_"))}
    env.update(
        {
            "DATABASE_URL": APP_URL,
            "DATABASE_MIGRATION_URL": MIGRATION_URL,
            "APP_ENV": "development",
            "WORKER_HEARTBEAT_SECONDS": "0.5",
            "WORKER_POLL_SECONDS": "0.2",
        }
    )
    env.update(extra)
    return env


def test_migrate_entrypoint_is_repeatable() -> None:
    for _ in range(2):
        proc = subprocess.run(
            [sys.executable, "-m", "app.migrate"], cwd=BACKEND, env=_env(), capture_output=True, text=True, timeout=60
        )
        assert proc.returncode == 0, proc.stderr
        assert migrate.head_revision() in proc.stderr
    assert "scribe_app_dev" not in proc.stderr and "scribe_owner_dev" not in proc.stderr


def test_worker_process_heartbeats_processes_jobs_and_stops_on_sigterm() -> None:
    superuser_sql("INSERT INTO job (id, kind) VALUES (gen_random_uuid(), 'noop')")
    proc = subprocess.Popen(
        [sys.executable, "-m", "app.worker"],
        cwd=BACKEND,
        env=_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        deadline = time.time() + 20
        while time.time() < deadline:
            done = superuser_sql("SELECT count(*) FROM job WHERE state = 'done'")[0][0]
            beat = superuser_sql("SELECT count(*) FROM worker_heartbeat WHERE stopped_at IS NULL")[0][0]
            if done and beat:
                break
            time.sleep(0.2)
        else:
            pytest.fail("worker did not heartbeat and process the job")
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=15) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
    assert superuser_sql("SELECT count(*) FROM worker_heartbeat WHERE stopped_at IS NOT NULL")[0][0] == 1


def test_app_refuses_production_start_with_default_secret() -> None:
    proc = subprocess.run(
        [sys.executable, "-c", "import app.main"],
        cwd=BACKEND,
        env=_env(APP_ENV="production"),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode != 0 and "APP_SECRET" in proc.stderr
