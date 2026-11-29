"""S1-04 business/actor scope through the API and jobs; S1-05 RLS, pooled-connection scope and composite FKs,
all asserted with the real scribe_app runtime role."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

import psycopg
import pytest
from psycopg import errors as pgerr
from sqlalchemy import text

from app.db import create_engine, scoped_transaction
from app.worker import Worker
from tests.conftest import APP_URL, ApiClient, app_connection, superuser_sql


@pytest.fixture
async def two_firms(client_factory: Callable[..., ApiClient]) -> dict[str, Any]:
    """Two independent businesses with identical names and identically named farmers and lots."""
    a, b = client_factory(), client_factory()
    await a.login("+919811111111")
    await b.login("+919822222222")
    ws_a = await a.create_workspace("Sharma Traders")
    ws_b = await b.create_workspace("Sharma Traders")
    farmer_a = await a.create_party("Ramesh", ["farmer"], locality="Baldi")
    farmer_b = await b.create_party("Ramesh", ["farmer"], locality="Baldi")
    lot_a = await a.create_lot(farmer_a["id"])
    lot_b = await b.create_lot(farmer_b["id"])
    assert farmer_a["short_ref"] == farmer_b["short_ref"] == "F-101"
    assert lot_a["short_ref"] == lot_b["short_ref"] == "L-0001"
    return {
        "a": a,
        "b": b,
        "ws_a": ws_a,
        "ws_b": ws_b,
        "farmer_a": farmer_a,
        "farmer_b": farmer_b,
        "lot_a": lot_a,
        "lot_b": lot_b,
    }


async def test_api_cross_business_reads_return_404(two_firms: dict[str, Any]) -> None:
    b: ApiClient = two_firms["b"]
    ws_a, farmer_a, lot_a = two_firms["ws_a"]["id"], two_firms["farmer_a"], two_firms["lot_a"]
    assert (await b.get(f"/api/workspaces/{ws_a}")).status_code == 404
    assert (await b.get(f"/api/workspaces/{ws_a}/memberships")).status_code == 404
    assert (await b.get(f"/api/parties/{farmer_a['id']}")).status_code == 404
    assert (await b.get(f"/api/parties/{farmer_a['id']}/balances")).status_code == 404
    assert (await b.get(f"/api/lots/{lot_a['id']}")).status_code == 404
    # Selecting the other business in the header does not grant access either.
    for path in ("/api/parties", "/api/lots", f"/api/lots/{lot_a['id']}"):
        r = await b.get(path, ws=ws_a)
        assert r.status_code == 404, path
        assert r.json()["error"]["code"] == "not_found"
    listed = (await b.get("/api/parties", params={"q": "ramesh"})).json()["items"]
    assert [p["id"] for p in listed] == [two_firms["farmer_b"]["id"]]
    lots = (await b.get("/api/lots")).json()["items"]
    assert [lot["id"] for lot in lots] == [two_firms["lot_b"]["id"]]
    me_b = (await b.get("/api/auth/me")).json()
    assert [m["workspace_id"] for m in me_b["memberships"]] == [two_firms["ws_b"]["id"]]


async def test_api_cross_business_writes_rejected(two_firms: dict[str, Any]) -> None:
    a: ApiClient = two_firms["a"]
    b: ApiClient = two_firms["b"]
    r = await b.lot_draft(two_firms["farmer_a"]["id"])
    assert r.status_code == 422 and "farmer_id" in r.json()["error"]["details"]["fields"]
    r = await b.post(f"/api/lots/{two_firms['lot_a']['id']}/arrivals/drafts", {"quantity": "5", "transport_paise": "0"})
    assert r.status_code == 404
    r = await b.patch(
        f"/api/workspaces/{two_firms['ws_a']['id']}/settings",
        {"expected_settings_version": 1, "business_name": "Hijacked"},
    )
    assert r.status_code == 404
    r = await b.post("/api/opening-balances/none", {"party_id": two_firms["farmer_a"]["id"]})
    assert r.status_code == 404
    draft = (await a.lot_draft(two_firms["farmer_a"]["id"])).json()
    for ws in (two_firms["ws_a"]["id"], two_firms["ws_b"]["id"]):
        assert (await b.get(f"/api/drafts/{draft['id']}", ws=ws)).status_code == 404
        assert (await b.confirm(draft, ws=ws)).status_code == 404
        assert (await b.post(f"/api/drafts/{draft['id']}/cancel", ws=ws)).status_code == 404
    assert (await a.get(f"/api/workspaces/{two_firms['ws_a']['id']}")).json()["business_name"] == "Sharma Traders"
    assert superuser_sql("SELECT count(*) FROM lot")[0][0] == 2


async def test_raw_app_role_without_scope_sees_and_writes_nothing(two_firms: dict[str, Any]) -> None:
    ws_a = two_firms["ws_a"]["id"]
    async with await psycopg.AsyncConnection.connect(APP_URL) as conn:
        for table in (
            "workspace",
            "membership",
            "party",
            "lot",
            "arrival",
            "quantity_movement",
            "journal",
            "journal_line",
            "draft",
            "confirmation_receipt",
            "audit_event",
            "outbox",
            "job",
        ):
            count = (await (await conn.execute(f"SELECT count(*) FROM {table}")).fetchone())[0]  # type: ignore[index]
            assert count == 0, table
        with pytest.raises(pgerr.InsufficientPrivilege):
            await conn.execute(
                "INSERT INTO party (workspace_id, id, short_ref, display_name, normalized_name) "
                "VALUES (%s, %s, 'F-999', 'Intruder', 'intruder')",
                (ws_a, uuid.uuid4()),
            )
    superuser_total = superuser_sql("SELECT count(*) FROM party")[0][0]
    assert superuser_total == 2


async def test_raw_app_role_scoped_to_other_business_cannot_read_or_change(two_firms: dict[str, Any]) -> None:
    ws_b = two_firms["ws_b"]["id"]
    farmer_a = two_firms["farmer_a"]["id"]
    async with await psycopg.AsyncConnection.connect(APP_URL) as conn, conn.transaction():
        await conn.execute("SELECT set_config('app.workspace_id', %s, true)", (ws_b,))
        rows = await (await conn.execute("SELECT id FROM party")).fetchall()
        assert [str(r[0]) for r in rows] == [two_firms["farmer_b"]["id"]]
        cur = await conn.execute("UPDATE party SET display_name = 'Changed' WHERE id = %s", (farmer_a,))
        assert cur.rowcount == 0
        with pytest.raises(pgerr.InsufficientPrivilege):
            await conn.execute(
                "INSERT INTO party (workspace_id, id, short_ref, display_name, normalized_name) "
                "VALUES (%s, %s, 'F-998', 'Cross', 'cross')",
                (two_firms["ws_a"]["id"], uuid.uuid4()),
            )
    assert superuser_sql("SELECT display_name FROM party WHERE id = %s", (farmer_a,)) == [("Ramesh",)]


async def test_pooled_connection_does_not_keep_previous_scope(two_firms: dict[str, Any]) -> None:
    engine = create_engine(APP_URL, pool_size=1)
    engine.pool._max_overflow = 0  # type: ignore[attr-defined]
    try:
        async with scoped_transaction(engine, workspace_id=uuid.UUID(two_firms["ws_a"]["id"]), user_id=None) as conn:
            pid_a = (await conn.execute(text("SELECT pg_backend_pid()"))).scalar()
            assert (await conn.execute(text("SELECT count(*) FROM party"))).scalar() == 1
        async with engine.connect() as conn:
            pid_b = (await conn.execute(text("SELECT pg_backend_pid()"))).scalar()
            assert pid_a == pid_b, "test requires the same pooled backend"
            setting = (await conn.execute(text("SELECT current_setting('app.workspace_id', true)"))).scalar()
            assert setting in ("", None)
            assert (await conn.execute(text("SELECT count(*) FROM party"))).scalar() == 0
            assert (await conn.execute(text("SELECT count(*) FROM lot"))).scalar() == 0
    finally:
        await engine.dispose()


async def test_composite_fk_rejects_cross_business_party_on_lot(two_firms: dict[str, Any]) -> None:
    ws_b = two_firms["ws_b"]["id"]
    farmer_a = two_firms["farmer_a"]["id"]
    event_b = superuser_sql("SELECT id, actor_user_id FROM business_event WHERE workspace_id = %s LIMIT 1", (ws_b,))[0]
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        superuser_sql(
            """
            INSERT INTO lot (workspace_id, id, short_ref, farmer_id, crop, normalized_crop, unit, charge_snapshot,
                             charge_snapshot_version, advance_context, business_event_id, created_by)
            VALUES (%s, %s, 'L-9999', %s, 'Tomato', 'tomato', 'crate', '{}', 1, '{}', %s, %s)
            """,
            (ws_b, uuid.uuid4(), farmer_a, event_b[0], event_b[1]),
        )
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        superuser_sql(
            "INSERT INTO arrival (workspace_id, id, lot_id, quantity, unit, business_event_id) "
            "VALUES (%s, %s, %s, 1, 'crate', %s)",
            (ws_b, uuid.uuid4(), two_firms["lot_a"]["id"], event_b[0]),
        )


async def test_runtime_role_is_not_privileged_and_tables_force_rls() -> None:
    (rolsuper, rolbypassrls, rolcreaterole, rolcreatedb) = superuser_sql(
        "SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb FROM pg_roles WHERE rolname = 'scribe_app'"
    )[0]
    assert not rolsuper and not rolbypassrls and not rolcreaterole and not rolcreatedb
    owned = superuser_sql(
        "SELECT c.relname FROM pg_class c JOIN pg_roles r ON r.oid = c.relowner WHERE r.rolname = 'scribe_app'"
    )
    assert owned == []
    owned_fn = superuser_sql(
        "SELECT p.proname FROM pg_proc p JOIN pg_roles r ON r.oid = p.proowner WHERE r.rolname = 'scribe_app'"
    )
    assert owned_fn == []
    assert superuser_sql("SELECT has_schema_privilege('scribe_app', 'public', 'CREATE')")[0][0] is False
    scoped = superuser_sql(
        """
        SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind = 'r'
          AND (EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attname = 'workspace_id')
               OR c.relname = 'workspace')
        """
    )
    assert len(scoped) >= 25
    assert [r[0] for r in scoped if not (r[1] and r[2])] == []
    assert superuser_sql("SELECT has_table_privilege('scribe_app', 'journal_line', 'UPDATE')")[0][0] is False
    assert superuser_sql("SELECT has_table_privilege('scribe_app', 'journal_line', 'DELETE')")[0][0] is False
    assert superuser_sql("SELECT has_table_privilege('scribe_app', 'business_event', 'DELETE')")[0][0] is False
    with psycopg.connect(APP_URL) as conn:
        assert conn.execute("SELECT current_user").fetchone()[0] == "scribe_app"  # type: ignore[index]


async def test_scope_is_transaction_local_not_session(two_firms: dict[str, Any]) -> None:
    conn = await app_connection()
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.workspace_id', %s, true)", (two_firms["ws_a"]["id"],))
            assert (await (await conn.execute("SELECT count(*) FROM lot")).fetchone())[0] == 1  # type: ignore[index]
        assert (await (await conn.execute("SELECT count(*) FROM lot")).fetchone())[0] == 0  # type: ignore[index]
    finally:
        await conn.close()


async def test_jobs_run_only_in_their_own_workspace(two_firms: dict[str, Any], app: Any) -> None:
    a: ApiClient = two_firms["a"]
    lot = await a.create_lot(two_firms["farmer_a"]["id"])
    receipt_ref = lot["arrivals"][0]["receipt_ref"]
    outbox_a = superuser_sql(
        "SELECT id FROM outbox WHERE workspace_id = %s AND payload->>'short_ref' = %s",
        (two_firms["ws_a"]["id"], receipt_ref),
    )[0][0]
    forged = uuid.uuid4()
    superuser_sql(
        "INSERT INTO job (id, workspace_id, kind, payload) VALUES (%s, %s, 'receipt_outbox', %s)",
        (forged, two_firms["ws_b"]["id"], psycopg.types.json.Jsonb({"outbox_id": str(outbox_a)})),
    )
    superuser_sql("UPDATE job SET next_attempt_at = now() + interval '1 hour' WHERE id <> %s", (forged,))
    worker = Worker(app.state.engine, app.state.settings, worker_id="iso")
    assert await worker.run_once() is True
    state, err = superuser_sql("SELECT state, last_error FROM job WHERE id = %s", (forged,))[0]
    assert state == "pending" and "LookupError" in err
    assert superuser_sql("SELECT state FROM outbox WHERE id = %s", (outbox_a,)) == [("pending",)]
    superuser_sql("UPDATE job SET next_attempt_at = now() WHERE id <> %s", (forged,))
    await worker.drain()
    assert superuser_sql("SELECT state FROM outbox WHERE id = %s", (outbox_a,)) == [("delivered_internal",)]
    pending = superuser_sql("SELECT count(*) FROM outbox WHERE state <> 'delivered_internal'")[0][0]
    assert pending == 0


async def test_dispatch_mode_exposes_only_job_rows(two_firms: dict[str, Any]) -> None:
    async with await psycopg.AsyncConnection.connect(APP_URL) as conn, conn.transaction():
        await conn.execute("SELECT set_config('app.job_dispatch', 'on', true)")
        jobs = (await (await conn.execute("SELECT count(*) FROM job")).fetchone())[0]  # type: ignore[index]
        assert jobs >= 4
        for table in ("outbox", "party", "lot", "audit_event"):
            n = (await (await conn.execute(f"SELECT count(*) FROM {table}")).fetchone())[0]  # type: ignore[index]
            assert n == 0, table
