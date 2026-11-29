"""Worker job handlers owned by slice 4 (reminders, WhatsApp intake/outbound)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.config import Settings, get_settings
from app.dayclose import amendments as _amendments  # noqa: F401
from app.dayclose import merge as _merge  # noqa: F401
from app.dayclose.kinds import day_close_reminder
from app.db import execute, fetch_all, set_local
from app.domain.values import utcnow

_SETTINGS: list[Settings] = []


def configure(settings: Settings) -> None:
    """The worker passes its settings so channel jobs use the same configuration as the process."""
    _SETTINGS[:] = [settings]


def _settings() -> Settings:
    return _SETTINGS[0] if _SETTINGS else get_settings()


async def enqueue_due_reminders(engine: AsyncEngine, now: datetime | None = None) -> int:
    """Creates one reminder job per business per day once its reminder time has passed. Never closes a day."""
    at = now or utcnow()
    async with engine.begin() as conn:
        due = await fetch_all(conn, "SELECT workspace_id, local_date FROM app_due_day_close_reminders(:at)", {"at": at})
        await set_local(conn, "app.job_dispatch", "on")
        for row in due:
            await execute(
                conn,
                """
                INSERT INTO job (id, workspace_id, kind, payload, idempotency_key)
                VALUES (:id, :ws, 'day_close_reminder', CAST(:p AS jsonb), :key)
                ON CONFLICT (idempotency_key) DO NOTHING
                """,
                {
                    "id": uuid.uuid4(),
                    "ws": row["workspace_id"],
                    "p": f'{{"local_date": "{row["local_date"].isoformat()}"}}',
                    "key": f"day_close_reminder:{row['workspace_id']}:{row['local_date'].isoformat()}",
                },
            )
        return len(due)


async def _reminder_job(conn: AsyncConnection, job: dict[str, Any]) -> None:
    await day_close_reminder(conn, UUID(str(job["workspace_id"])), date.fromisoformat(job["payload"]["local_date"]))


async def _whatsapp_webhook_job(conn: AsyncConnection, job: dict[str, Any]) -> None:
    from app.channels.service import process_delivery

    await process_delivery(conn.engine, UUID(job["payload"]["delivery_id"]), _settings())


async def _whatsapp_send_job(conn: AsyncConnection, job: dict[str, Any]) -> None:
    from app.channels.outbox import send_outbound

    await send_outbound(conn.engine, UUID(job["payload"]["outbound_id"]), _settings())


async def _whatsapp_followup_job(conn: AsyncConnection, job: dict[str, Any]) -> None:
    from app.channels.service import followup

    await followup(conn.engine, job["payload"])


JOB_HANDLERS = {
    "whatsapp_followup": _whatsapp_followup_job,
    "day_close_reminder": _reminder_job,
    "whatsapp_webhook": _whatsapp_webhook_job,
    "whatsapp_send": _whatsapp_send_job,
}
