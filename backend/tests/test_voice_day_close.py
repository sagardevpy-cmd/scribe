"""app_day_close_sources: owner-only, workspace-scoped listing of unfinished/failed sources across staff."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import psycopg
import pytest

from tests.conftest import ApiClient, app_connection, superuser_sql


@pytest.fixture(autouse=True)
def _manual_confirm(request: pytest.FixtureRequest) -> None:
    """These tests exercise draft cards; D41 auto-record has its own tests (test_voice_d41.py)."""
    if "app" in request.fixturenames:
        request.getfixturevalue("app").state.settings.voice_auto_record = False


async def owner_user_id(c: ApiClient) -> str:
    return (await c.get("/api/auth/me", ws=False)).json()["user"]["id"]


async def call(ws: str, uid: str, d: date, scope_ws: str | None = None) -> list[tuple]:
    conn = await app_connection(scope_ws or ws, uid)
    try:
        cur = await conn.execute("SELECT id::text, stage FROM app_day_close_sources(%s, %s)", (ws, d))
        return await cur.fetchall()
    finally:
        await conn.close()


async def test_lists_unfinished_and_failed_sources_but_not_clarifications(owner: ApiClient) -> None:
    ids = []
    for i in range(3):
        r = await owner.post("/api/messages/text", {"client_request_id": f"dayclose-{i:04d}", "text": f"note {i}"})
        ids.append(r.json()["source_id"])
    superuser_sql("UPDATE source_message SET stage = 'failed' WHERE id = %s", (ids[1],))
    superuser_sql("UPDATE source_message SET stage = 'clarification' WHERE id = %s", (ids[2],))
    uid = await owner_user_id(owner)
    today = date.today() + timedelta(days=1)
    rows = await call(owner.ws or "", uid, today)
    assert sorted(rows) == sorted([(ids[0], "received"), (ids[1], "failed")])
    assert await call(owner.ws or "", uid, date(2000, 1, 1)) == []


async def test_requires_matching_scope_and_close_day(owner: ApiClient, client_factory: Any) -> None:
    await owner.post("/api/messages/text", {"client_request_id": "dayclose-x001", "text": "x"})
    other = client_factory()
    await other.login("+919800000888")
    await other.create_workspace("Other Traders")
    uid = await owner_user_id(owner)
    other_uid = await owner_user_id(other)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        await call(owner.ws or "", uid, date.today(), scope_ws=other.ws)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        await call(owner.ws or "", other_uid, date.today())
    # direct table reads stay actor-scoped for the runtime role
    conn = await app_connection(owner.ws, other_uid)
    try:
        cur = await conn.execute("SELECT count(*) FROM source_message")
        assert (await cur.fetchone())[0] == 0
    finally:
        await conn.close()
