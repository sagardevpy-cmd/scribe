"""Durable job loop: leases jobs with FOR UPDATE SKIP LOCKED, processes each inside its own workspace scope,
retries with backoff, writes a heartbeat row and stops cleanly on SIGTERM."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import socket
import sys
import uuid
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.config import Settings, get_settings
from app.dayclose.jobs import ENGINE_HANDLERS as S4_ENGINE_HANDLERS
from app.dayclose.jobs import JOB_HANDLERS as S4_JOB_HANDLERS
from app.dayclose.jobs import configure as configure_s4_jobs
from app.dayclose.jobs import enqueue_due_reminders
from app.db import create_engine, execute, fetch_one, scoped_transaction, set_local, set_scope
from app.domain.values import utcnow
from app.voice.pipeline import ENGINE_JOB_HANDLERS as VOICE_JOB_HANDLERS
from app.voice.resume import on_receipt as voice_on_receipt

log = logging.getLogger("app.worker")

LEASE = timedelta(seconds=60)
MAX_BACKOFF = timedelta(hours=1)

Handler = Callable[[AsyncConnection, dict[str, Any]], Awaitable[None]]


async def _noop(conn: AsyncConnection, job: dict[str, Any]) -> None:
    return None


async def _receipt_outbox(conn: AsyncConnection, job: dict[str, Any]) -> None:
    outbox_id = UUID(job["payload"]["outbox_id"])
    row = await fetch_one(
        conn, "SELECT id, state, kind, payload FROM outbox WHERE id = :id FOR UPDATE", {"id": outbox_id}
    )
    if row is None:
        raise LookupError("outbox row not visible in job workspace")
    if row["state"] == "pending":
        await execute(
            conn,
            "UPDATE outbox SET state = 'delivered_internal', delivered_at = now(), attempts = attempts + 1 "
            "WHERE id = :id",
            {"id": outbox_id},
        )
        if row["kind"] == "receipt":
            for hook in RECEIPT_HOOKS:
                await hook(conn, job["workspace_id"], row["payload"])


# Post-commit reactions to confirmed receipts (same transaction as the outbox delivery mark, so durable).
RECEIPT_HOOKS: list[Callable[[AsyncConnection, Any, dict[str, Any]], Awaitable[None]]] = [voice_on_receipt]

HANDLERS: dict[str, Handler] = {"noop": _noop, "receipt_outbox": _receipt_outbox}
HANDLERS.update(S4_JOB_HANDLERS)

# Handlers that manage their own short transactions (provider calls must not run inside one).
EngineHandler = Callable[[AsyncEngine, Settings, dict[str, Any]], Awaitable[None]]
ENGINE_HANDLERS: dict[str, EngineHandler] = dict(VOICE_JOB_HANDLERS)
ENGINE_HANDLERS.update(S4_ENGINE_HANDLERS)


def backoff(attempts: int) -> timedelta:
    return min(timedelta(seconds=5 * 2 ** max(0, attempts - 1)), MAX_BACKOFF)


class Worker:
    def __init__(
        self,
        engine: AsyncEngine,
        settings: Settings,
        worker_id: str | None = None,
        lease: timedelta = LEASE,
    ):
        self.engine = engine
        self.settings = settings
        self.lease = lease
        self.worker_id = worker_id or f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        self.stopping = asyncio.Event()
        configure_s4_jobs(settings)

    async def heartbeat(self) -> None:
        async with self.engine.begin() as conn:
            await execute(
                conn,
                """
                INSERT INTO worker_heartbeat (worker_id, hostname, pid, last_heartbeat_at)
                VALUES (:id, :host, :pid, now())
                ON CONFLICT (worker_id) DO UPDATE SET last_heartbeat_at = now(), stopped_at = NULL
                """,
                {"id": self.worker_id, "host": socket.gethostname(), "pid": os.getpid()},
            )
            await execute(conn, "DELETE FROM rate_limit_hit WHERE created_at < now() - interval '1 day'")
        try:
            await enqueue_due_reminders(self.engine)
        except Exception:
            log.exception("day-close reminder scheduling failed")

    async def mark_stopped(self) -> None:
        async with self.engine.begin() as conn:
            await execute(
                conn, "UPDATE worker_heartbeat SET stopped_at = now() WHERE worker_id = :id", {"id": self.worker_id}
            )

    async def claim(self) -> dict[str, Any] | None:
        async with self.engine.begin() as conn:
            await set_scope(conn, workspace_id=None, user_id=None)
            # Dispatch mode only exposes job lease rows; the payload work runs later under the job's workspace.
            await set_local(conn, "app.job_dispatch", "on")
            job = await fetch_one(
                conn,
                """
                SELECT id, workspace_id, kind, payload, attempts, max_attempts FROM job
                WHERE state IN ('pending', 'running') AND next_attempt_at <= now()
                  AND (lease_until IS NULL OR lease_until < now())
                ORDER BY next_attempt_at
                FOR UPDATE SKIP LOCKED
                LIMIT 1
                """,
            )
            if job is None:
                return None
            await execute(
                conn,
                "UPDATE job SET state = 'running', attempts = attempts + 1, lease_until = :lease, leased_by = :by, "
                "updated_at = now() WHERE id = :id",
                {"lease": utcnow() + self.lease, "by": self.worker_id, "id": job["id"]},
            )
            job["attempts"] += 1
            return job

    async def _finish(self, job: dict[str, Any], error: str | None) -> None:
        async with self.engine.begin() as conn:
            await set_local(conn, "app.job_dispatch", "on")
            if error is None:
                await execute(
                    conn,
                    "UPDATE job SET state = 'done', lease_until = NULL, completed_at = now(), last_error = NULL, "
                    "updated_at = now() WHERE id = :id AND leased_by = :by",
                    {"id": job["id"], "by": self.worker_id},
                )
                return
            dead = job["attempts"] >= job["max_attempts"]
            await execute(
                conn,
                "UPDATE job SET state = :state, lease_until = NULL, next_attempt_at = :next, last_error = :err, "
                "updated_at = now() WHERE id = :id AND leased_by = :by",
                {
                    "state": "dead" if dead else "pending",
                    "next": utcnow() + backoff(job["attempts"]),
                    "err": error[:500],
                    "id": job["id"],
                    "by": self.worker_id,
                },
            )

    async def renew_lease(self, job: dict[str, Any]) -> bool:
        async with self.engine.begin() as conn:
            await set_local(conn, "app.job_dispatch", "on")
            row = await fetch_one(
                conn,
                "UPDATE job SET lease_until = :lease, updated_at = now() "
                "WHERE id = :id AND leased_by = :by AND state = 'running' RETURNING id",
                {"lease": utcnow() + self.lease, "id": job["id"], "by": self.worker_id},
            )
        return row is not None

    async def _run_with_renewal(self, job: dict[str, Any], work: Awaitable[None]) -> bool:
        """Run a long job while renewing its lease; abort the work if the lease is lost. Returns False on loss."""
        task = asyncio.ensure_future(work)
        interval = max(self.lease.total_seconds() / 3, 0.05)
        while True:
            done, _ = await asyncio.wait({task}, timeout=interval)
            if done:
                task.result()
                return True
            try:
                renewed = await self.renew_lease(job)
            except Exception:
                log.exception("lease renewal failed for job %s", job["id"])
                renewed = False
            if not renewed:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
                log.warning("job %s lease lost; work abandoned to the new holder", job["id"])
                return False

    async def process(self, job: dict[str, Any]) -> None:
        handler = HANDLERS.get(job["kind"])
        engine_handler = ENGINE_HANDLERS.get(job["kind"])
        job["leased_by"] = self.worker_id
        try:
            if engine_handler is not None:
                if not await self._run_with_renewal(job, engine_handler(self.engine, self.settings, job)):
                    return
            elif handler is None:
                raise LookupError(f"unknown job kind {job['kind']}")
            else:
                async with scoped_transaction(self.engine, workspace_id=job["workspace_id"], user_id=None) as conn:
                    await handler(conn, job)
        except Exception as exc:
            log.warning(
                "job %s (%s) failed attempt %s: %s", job["id"], job["kind"], job["attempts"], type(exc).__name__
            )
            await self._finish(job, f"{type(exc).__name__}: {exc}")
            return
        await self._finish(job, None)

    async def run_once(self) -> bool:
        job = await self.claim()
        if job is None:
            return False
        await self.process(job)
        return True

    async def drain(self, limit: int = 1000) -> int:
        n = 0
        while n < limit and await self.run_once():
            n += 1
        return n

    async def _heartbeat_loop(self) -> None:
        while not self.stopping.is_set():
            try:
                await self.heartbeat()
            except Exception:
                log.exception("heartbeat failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.stopping.wait(), timeout=self.settings.worker_heartbeat_seconds)

    async def run(self) -> None:
        log.info("worker %s starting", self.worker_id)
        beat = asyncio.create_task(self._heartbeat_loop())
        try:
            while not self.stopping.is_set():
                try:
                    worked = await self.run_once()
                except Exception:
                    log.exception("job loop error")
                    worked = False
                if not worked:
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(self.stopping.wait(), timeout=self.settings.worker_poll_seconds)
        finally:
            self.stopping.set()
            await beat
            try:
                await self.mark_stopped()
            except Exception:
                log.exception("could not record worker stop")
            log.info("worker %s stopped", self.worker_id)


class InProcessWorker:
    """The same Worker loop running as a task inside the web process (RUN_WORKER_IN_PROCESS=true). Jobs stay in
    PostgreSQL, so a host that stops the process loses no work: leases expire and the next start resumes them."""

    def __init__(self, worker: Worker, engine: AsyncEngine, task: asyncio.Task[None]):
        self.worker = worker
        self.engine = engine
        self.task = task

    async def stop(self, grace_seconds: float = 20.0) -> None:
        self.worker.stopping.set()
        try:
            await asyncio.wait_for(asyncio.shield(self.task), timeout=grace_seconds)
        except TimeoutError:
            log.warning("in-process worker did not stop within %ss; cancelling", grace_seconds)
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.task
        except Exception:
            log.exception("in-process worker ended with an error")
        finally:
            await self.engine.dispose()


def _log_task_end(task: asyncio.Task[None]) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("in-process worker crashed", exc_info=task.exception())


async def start_in_process(settings: Settings) -> InProcessWorker:
    engine = create_engine(settings.database_url, pool_size=2)
    worker = Worker(engine, settings)
    task = asyncio.create_task(worker.run(), name=f"worker-{worker.worker_id}")
    task.add_done_callback(_log_task_end)
    return InProcessWorker(worker, engine, task)


async def amain() -> None:
    settings = get_settings()
    logging.basicConfig(level=settings.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s %(message)s")
    engine = create_engine(settings.database_url, pool_size=2)
    worker = Worker(engine, settings)
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, worker.stopping.set)
    try:
        await worker.run()
    finally:
        await engine.dispose()


def main() -> int:
    asyncio.run(amain())
    return 0


if __name__ == "__main__":
    sys.exit(main())
