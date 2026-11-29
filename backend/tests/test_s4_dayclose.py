"""S4-07, S4-08, S4-17, S4-18, D-11..D-14, I-08: day close, lot carry/close and serialization with posting."""

from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta
from typing import Any

import psycopg
import pytest

from app.dayclose.jobs import enqueue_due_reminders
from app.domain.values import today_kolkata, utcnow
from app.worker import Worker
from tests.conftest import SUPER_URL, ApiClient, superuser_sql


async def add_staff(owner: ApiClient, client_factory: Any, phone: str, role: str) -> ApiClient:
    r = await owner.post("/api/invites", {"phone": phone, "role_preset": role})
    assert r.status_code == 201, r.text
    staff = client_factory(owner.app)
    await staff.login(phone)
    r = await staff.post(f"/api/invites/{r.json()['token']}/accept", ws=False)
    assert r.status_code == 200, r.text
    staff.ws = owner.ws
    return staff


async def close_draft(owner: ApiClient, **body: Any) -> dict[str, Any]:
    r = await owner.post("/api/day-close/drafts", body)
    assert r.status_code == 201, r.text
    return r.json()


async def test_only_owner_can_close_day(owner: ApiClient, client_factory: Any) -> None:
    for role in ("sales", "payments", "trusted"):
        staff = await add_staff(owner, client_factory, f"+9198123400{len(role):02d}", role)
        r = await staff.post("/api/day-close/drafts", {})
        assert r.status_code == 403, (role, r.text)


async def test_close_requires_pending_work_resolution_then_closes(owner: ApiClient, farmer: dict) -> None:
    lot = await owner.create_lot(farmer["id"])
    r = await owner.lot_draft(farmer["id"], quantity="5")
    pending = r.json()
    draft = await close_draft(owner)
    assert draft["status"] == "blocked" and not draft["can_confirm"]
    p = draft["preview"]
    assert [d["id"] for d in p["pending_drafts"]] == [pending["id"]]
    assert p["open_lots"][0]["id"] == lot["id"] and p["open_lots"][0]["needs_disposition"] is True
    assert set(p["missing_fields"]) == {"pending_drafts", "lot_dispositions"}
    assert (await owner.confirm(draft)).status_code == 409

    assert (await owner.post(f"/api/drafts/{pending['id']}/cancel")).status_code == 200
    carry = (await owner.post(f"/api/lots/{lot['id']}/carry/drafts", {})).json()
    assert carry["kind"] == "lot_carry" and carry["preview"]["quantity"] == "40"
    r = await owner.confirm(carry)
    assert r.status_code == 200, r.text

    draft = await close_draft(owner)
    assert draft["can_confirm"], draft["preview"]["blockers"]
    assert draft["preview"]["open_lots"][0]["disposition"] == "carry"
    key = f"close-{uuid.uuid4()}"
    r1 = await owner.confirm(draft, key)
    assert r1.status_code == 200, r1.text
    r2 = await owner.confirm(draft, key)
    assert r2.status_code == 200 and r2.json()["receipt"]["id"] == r1.json()["receipt"]["id"]
    day = (await owner.get("/api/business-days/current")).json()
    assert day["status"] == "closed" and len(day["close_snapshot_hash"]) == 64
    assert day["snapshot"]["open_lots"][0]["disposition"] == "carry"
    assert superuser_sql("SELECT count(*) FROM day_close_snapshot")[0][0] == 1
    assert superuser_sql("SELECT count(*) FROM business_event WHERE kind = 'day_close'")[0][0] == 1

    r = await owner.post("/api/day-close/drafts", {})
    assert r.status_code == 409 and r.json()["error"]["code"] == "day_already_closed"

    # Carried lot keeps its id and stock; the closed day rejects later postings.
    lot_now = (await owner.get(f"/api/lots/{lot['id']}")).json()
    assert lot_now["id"] == lot["id"] and lot_now["available_quantity"] == "40" and lot_now["status"] == "open"
    late = (await owner.lot_draft(farmer["id"])).json()
    r = await owner.confirm(late)
    assert r.status_code == 409 and r.json()["error"]["code"] == "day_closed"
    assert superuser_sql("SELECT count(*) FROM lot")[0][0] == 1


async def test_failed_source_exclusion_is_recorded_not_processed(owner: ApiClient, farmer: dict) -> None:
    delivery = uuid.uuid4()
    inbound = uuid.uuid4()
    superuser_sql(
        "INSERT INTO whatsapp_webhook_delivery (id, body_sha256, body) VALUES (%s, %s, '{}')",
        (delivery, uuid.uuid4().hex),
    )
    superuser_sql(
        "INSERT INTO whatsapp_inbound (id, provider_message_id, delivery_id, wa_id, phone_number_id, message_type, "
        "payload, state, workspace_id, error) VALUES (%s, 'wamid.F1', %s, '919800000001', 'pn', 'audio', '{}', "
        "'failed', %s, 'media download failed')",
        (inbound, delivery, owner.ws),
    )
    draft = await close_draft(owner)
    assert draft["preview"]["missing_fields"] == ["failed_sources"]
    assert draft["preview"]["failed_sources"][0]["id"] == str(inbound)

    r = await owner.patch(
        f"/api/drafts/{draft['id']}",
        {"expected_revision": 1, "patch": {"exclusions": [{"source_id": str(inbound), "reason": "Noise only"}]}},
    )
    assert r.status_code == 200, r.text
    draft = r.json()
    assert draft["can_confirm"]
    assert draft["preview"]["exceptions"] == [
        {"source_id": str(inbound), "source_type": "whatsapp_inbound", "reason": "Noise only"}
    ]
    r = await owner.confirm(draft)
    assert r.status_code == 200, r.text
    assert superuser_sql("SELECT reason FROM day_close_exception")[0][0] == "Noise only"
    assert superuser_sql("SELECT state FROM whatsapp_inbound WHERE id = %s", (inbound,))[0][0] == "failed"
    day = (await owner.get("/api/business-days/current")).json()
    assert day["exceptions"][0]["reason"] == "Noise only"


async def test_exclusion_cannot_waive_pending_draft(owner: ApiClient, farmer: dict) -> None:
    pending = (await owner.lot_draft(farmer["id"])).json()
    draft = await close_draft(owner, exclusions=[{"source_id": pending["id"], "reason": "skip it"}])
    assert not draft["can_confirm"]
    assert "pending_drafts" in draft["preview"]["missing_fields"]
    assert any("ignored" in w for w in draft["preview"]["warnings"])


async def test_reminder_and_midnight_never_close(owner: ApiClient, app: Any) -> None:
    yesterday = today_kolkata() - timedelta(days=1)
    superuser_sql(
        "INSERT INTO business_day (workspace_id, id, local_date) VALUES (%s, %s, %s)",
        (owner.ws, uuid.uuid4(), yesterday),
    )
    superuser_sql("UPDATE workspace SET day_close_reminder_time = '00:00' WHERE id = %s", (owner.ws,))
    assert await enqueue_due_reminders(app.state.engine) == 1
    assert await enqueue_due_reminders(app.state.engine) == 1  # job is idempotent per day
    await Worker(app.state.engine, app.state.settings, worker_id="rem").drain()
    rows = superuser_sql("SELECT local_date, status FROM business_day ORDER BY local_date")
    assert all(status == "open" for _, status in rows)
    notes = (await owner.get("/api/notifications")).json()
    assert [n["kind"] for n in notes["items"]] == ["day_close_reminder"]
    assert notes["unread_count"] == 1
    # The explicit earlier day stays open until the owner closes it.
    draft = await close_draft(owner, business_date=yesterday.isoformat())
    assert (await owner.confirm(draft)).status_code == 200
    status = superuser_sql("SELECT status FROM business_day WHERE local_date = %s", (yesterday,))[0][0]
    assert status == "closed"
    assert superuser_sql("SELECT status FROM business_day WHERE local_date = %s", (today_kolkata(),))[0][0] == "open"


async def test_posting_ordered_after_close_is_rejected(owner: ApiClient, farmer: dict) -> None:
    """S4-17: a confirmation waiting on the day row while a close commits must fail, not post into the day."""
    draft = (await owner.lot_draft(farmer["id"])).json()
    superuser_sql(
        "INSERT INTO business_day (workspace_id, id, local_date) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
        (owner.ws, uuid.uuid4(), today_kolkata()),
    )
    blocker = await psycopg.AsyncConnection.connect(SUPER_URL)
    try:
        await blocker.execute(
            "SELECT id FROM business_day WHERE workspace_id = %s AND local_date = %s FOR UPDATE",
            (owner.ws, today_kolkata()),
        )
        confirm = asyncio.create_task(owner.confirm(draft))
        await asyncio.sleep(0.5)
        assert not confirm.done(), "confirmation must wait for the day-close lock"
        await blocker.execute(
            "UPDATE business_day SET status = 'closed', closed_at = now() WHERE workspace_id = %s AND local_date = %s",
            (owner.ws, today_kolkata()),
        )
        await blocker.commit()
        r = await confirm
    finally:
        await blocker.close()
    assert r.status_code == 409 and r.json()["error"]["code"] == "day_closed"
    assert superuser_sql("SELECT count(*) FROM business_event WHERE kind = 'lot_intake'")[0][0] == 0


async def test_concurrent_close_and_confirmation_never_both_post(owner: ApiClient, farmer: dict) -> None:
    close = await close_draft(owner)
    assert close["can_confirm"]
    arrival = (await owner.lot_draft(farmer["id"])).json()
    r_close, r_post = await asyncio.gather(owner.confirm(close), owner.confirm(arrival))
    closed = superuser_sql("SELECT status FROM business_day WHERE local_date = %s", (today_kolkata(),))[0][0]
    posted = superuser_sql("SELECT count(*) FROM business_event WHERE kind = 'lot_intake'")[0][0]
    if r_close.status_code == 200:
        assert r_post.status_code == 409 and posted == 0 and closed == "closed"
    else:
        # The close preview changed (new pending draft or posting): owner must review again.
        assert r_close.json()["error"]["code"] == "preview_changed"
        assert closed == "open"
        assert r_post.status_code == 200 and posted == 1


async def test_revoked_member_cannot_confirm_and_revocation_serializes(
    owner: ApiClient, farmer: dict, client_factory: Any
) -> None:
    staff = await add_staff(owner, client_factory, "+919812340099", "sales")
    draft = (await staff.lot_draft(farmer["id"])).json()
    members = (await owner.get(f"/api/workspaces/{owner.ws}/memberships")).json()["items"]
    staff_mid = next(m["membership_id"] for m in members if m["role_preset"] == "sales")

    blocker = await psycopg.AsyncConnection.connect(SUPER_URL)
    try:
        await blocker.execute("SELECT id FROM membership WHERE id = %s FOR UPDATE", (staff_mid,))
        confirm = asyncio.create_task(staff.confirm(draft))
        await asyncio.sleep(0.5)
        assert not confirm.done(), "confirmation must wait for the revocation lock"
        await blocker.execute(
            "UPDATE membership SET status = 'revoked', revoked_at = now() WHERE id = %s", (staff_mid,)
        )
        await blocker.commit()
        r = await confirm
    finally:
        await blocker.close()
    assert r.status_code == 404
    assert superuser_sql("SELECT count(*) FROM business_event WHERE kind = 'lot_intake'")[0][0] == 0
    assert (await staff.get("/api/lots")).status_code == 404


async def test_concurrent_revoke_and_confirm_ordered(owner: ApiClient, farmer: dict, client_factory: Any) -> None:
    staff = await add_staff(owner, client_factory, "+919812340098", "sales")
    draft = (await staff.lot_draft(farmer["id"])).json()
    members = (await owner.get(f"/api/workspaces/{owner.ws}/memberships")).json()["items"]
    staff_mid = next(m["membership_id"] for m in members if m["role_preset"] == "sales")
    r_conf, r_rev = await asyncio.gather(
        staff.confirm(draft), owner.patch(f"/api/memberships/{staff_mid}", {"status": "revoked"})
    )
    assert r_rev.status_code == 200
    posted = superuser_sql("SELECT count(*) FROM business_event WHERE kind = 'lot_intake'")[0][0]
    if r_conf.status_code == 200:
        assert posted == 1
        # The commit was ordered before revocation: its event predates the revocation timestamp.
        rows = superuser_sql(
            "SELECT e.posted_at <= m.revoked_at FROM business_event e, membership m "
            "WHERE e.kind = 'lot_intake' AND m.id = %s",
            (staff_mid,),
        )
        assert rows[0][0] is True
    else:
        assert r_conf.status_code == 404 and posted == 0


async def test_lot_close_requires_disposition(owner: ApiClient, farmer: dict, client_factory: Any) -> None:
    lot = await owner.create_lot(farmer["id"], quantity="10")
    r = await owner.post(f"/api/lots/{lot['id']}/close/drafts", {})
    assert r.status_code == 409 and r.json()["error"]["code"] == "lot_not_ready"
    sales = await add_staff(owner, client_factory, "+919812340097", "sales")
    r = await sales.post(f"/api/lots/{lot['id']}/close/drafts", {})
    assert r.status_code == 403

    r = await owner.post(f"/api/lots/{lot['id']}/returns/drafts", {"quantity": "10", "reason": "Unsold, taken back"})
    if r.status_code != 201:
        pytest.fail(f"lot_return draft (slice 3) unavailable: {r.status_code} {r.text}")
    assert (await owner.confirm(r.json())).status_code == 200
    r = await owner.post(f"/api/lots/{lot['id']}/close/drafts", {})
    assert r.status_code == 201, r.text
    draft = r.json()
    assert draft["preview"]["disposition"]["returned"] == "10"
    assert (await owner.confirm(draft)).status_code == 200
    lot_now = (await owner.get(f"/api/lots/{lot['id']}")).json()
    assert lot_now["status"] == "closed" and lot_now["available_quantity"] == "0"
    r = await owner.post(f"/api/lots/{lot['id']}/close/drafts", {})
    assert r.status_code == 409


async def test_carry_rules(owner: ApiClient, farmer: dict) -> None:
    lot = await owner.create_lot(farmer["id"], quantity="7")
    carry = (await owner.post(f"/api/lots/{lot['id']}/carry/drafts", {})).json()
    assert carry["preview"]["to_date"] == (today_kolkata() + timedelta(days=1)).isoformat()
    assert (await owner.confirm(carry)).status_code == 200
    r = await owner.post(f"/api/lots/{lot['id']}/carry/drafts", {})
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_carried"
    r = await owner.post(f"/api/lots/{uuid.uuid4()}/carry/drafts", {})
    assert r.status_code == 404
    future = (utcnow() + timedelta(days=3)).date().isoformat()
    r = await owner.post(f"/api/lots/{lot['id']}/carry/drafts", {"from_date": future})
    assert r.status_code == 422
