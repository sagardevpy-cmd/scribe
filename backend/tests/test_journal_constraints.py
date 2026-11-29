"""Deferred commit-time journal check: posted journals need >= 2 lines and balanced nonzero totals."""

from __future__ import annotations

import uuid
from typing import Any

import psycopg
import pytest
from psycopg import errors as pgerr

from tests.conftest import APP_URL, ApiClient, superuser_sql


async def _event(conn: psycopg.AsyncConnection, ws: str, user_id: str) -> str:
    day = uuid.uuid4()
    await conn.execute(
        "INSERT INTO business_day (workspace_id, id, local_date) VALUES (%s, %s, current_date) ON CONFLICT DO NOTHING",
        (ws, day),
    )
    day_id = (await (await conn.execute("SELECT id FROM business_day WHERE local_date = current_date")).fetchone())[0]  # type: ignore[index]
    ev = uuid.uuid4()
    await conn.execute(
        "INSERT INTO business_event (workspace_id, id, kind, actor_user_id, idempotency_key, business_day_id, "
        "effective_date, posting_date) VALUES (%s, %s, 'test', %s, %s, %s, current_date, current_date)",
        (ws, ev, user_id, f"k-{ev}", day_id),
    )
    return str(ev)


async def _journal(conn: psycopg.AsyncConnection, ws: str, ev: str, lines: list[tuple[str, int, int]]) -> None:
    jid = uuid.uuid4()
    await conn.execute(
        "INSERT INTO journal (workspace_id, id, business_event_id, effective_date, posting_date) "
        "VALUES (%s, %s, %s, current_date, current_date)",
        (ws, jid, ev),
    )
    for n, (account, dr, cr) in enumerate(lines, start=1):
        await conn.execute(
            "INSERT INTO journal_line (workspace_id, id, journal_id, line_no, account, debit_paise, credit_paise) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (ws, uuid.uuid4(), jid, n, account, dr, cr),
        )


async def _attempt(owner: ApiClient, lines: list[tuple[str, int, int]]) -> None:
    ws = owner.ws
    user_id = (await owner.get("/api/auth/me")).json()["user"]["id"]
    async with await psycopg.AsyncConnection.connect(APP_URL) as conn, conn.transaction():
        await conn.execute("SELECT set_config('app.workspace_id', %s, true)", (ws,))
        ev = await _event(conn, ws, user_id)  # type: ignore[arg-type]
        await _journal(conn, ws, ev, lines)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "lines",
    [
        [],
        [("cash", 1000, 0)],
        [("cash", 1000, 0), ("bank", 0, 999)],
        [("cash", 1000, 0), ("bank", 1000, 0)],
    ],
    ids=["no-lines", "single-line", "unbalanced", "debits-only"],
)
async def test_invalid_journal_rejected_at_commit(owner: ApiClient, lines: list[Any]) -> None:
    with pytest.raises(pgerr.CheckViolation, match="journal"):
        await _attempt(owner, lines)
    assert superuser_sql("SELECT count(*) FROM journal")[0][0] == 0
    assert superuser_sql("SELECT count(*) FROM business_event")[0][0] == 0


async def test_balanced_journal_commits(owner: ApiClient) -> None:
    await _attempt(owner, [("cash", 2500, 0), ("opening_balance_control", 0, 1500), ("bank", 0, 1000)])
    assert superuser_sql("SELECT count(*) FROM journal_line")[0][0] == 3


async def test_zero_and_two_sided_lines_rejected_by_row_check(owner: ApiClient) -> None:
    with pytest.raises(pgerr.CheckViolation):
        await _attempt(owner, [("cash", 0, 0), ("bank", 0, 0)])
    with pytest.raises(pgerr.CheckViolation):
        await _attempt(owner, [("cash", 100, 100), ("bank", 0, 0)])


async def test_unknown_account_rejected(owner: ApiClient) -> None:
    with pytest.raises(pgerr.CheckViolation):
        await _attempt(owner, [("suspense", 100, 0), ("cash", 0, 100)])


async def test_scope_switch_cannot_hide_unbalanced_journal(owner: ApiClient, client_factory: Any) -> None:
    other = client_factory()
    await other.login("+919800000077")
    other_ws = (await other.create_workspace("Other"))["id"]
    ws = owner.ws
    user_id = (await owner.get("/api/auth/me")).json()["user"]["id"]
    with pytest.raises(pgerr.CheckViolation):
        async with await psycopg.AsyncConnection.connect(APP_URL) as conn, conn.transaction():
            await conn.execute("SELECT set_config('app.workspace_id', %s, true)", (ws,))
            ev = await _event(conn, ws, user_id)  # type: ignore[arg-type]
            await _journal(conn, ws, ev, [("cash", 500, 0)])  # type: ignore[arg-type]
            await conn.execute("SELECT set_config('app.workspace_id', %s, true)", (other_ws,))


async def test_posted_ledger_rows_are_immutable_for_runtime_role(owner: ApiClient, farmer: dict[str, Any]) -> None:
    await owner.create_lot(farmer["id"])
    async with await psycopg.AsyncConnection.connect(APP_URL) as conn:
        for stmt in (
            "UPDATE journal_line SET debit_paise = debit_paise + 1",
            "DELETE FROM journal_line",
            "DELETE FROM quantity_movement",
            "UPDATE confirmation_receipt SET summary = 'x'",
            "DELETE FROM audit_event",
        ):
            async with conn.transaction():
                await conn.execute("SELECT set_config('app.workspace_id', %s, true)", (owner.ws,))
                with pytest.raises(pgerr.InsufficientPrivilege):
                    await conn.execute(stmt)
                raise psycopg.Rollback()
