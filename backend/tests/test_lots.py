"""S1-07 draft/confirm effects, S1-08 quantity rules, S1-09 handling charges and repeat arrival/advance."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest

from app.worker import Worker
from tests.conftest import CHARGES, ApiClient, superuser_sql


def journal_rows() -> list[tuple]:
    return superuser_sql(
        "SELECT jl.account, jl.debit_paise, jl.credit_paise, p.short_ref FROM journal_line jl "
        "LEFT JOIN party p ON p.id = jl.party_id ORDER BY jl.journal_id, jl.line_no"
    )


def counts() -> dict[str, int]:
    tables = (
        "lot",
        "arrival",
        "quantity_movement",
        "journal",
        "journal_line",
        "confirmation_receipt",
        "business_event",
        "outbox",
        "audit_event",
    )
    return {t: superuser_sql(f"SELECT count(*) FROM {t}")[0][0] for t in tables}


async def test_forty_crates_with_farmer_labour(owner: ApiClient, farmer: dict[str, Any]) -> None:
    before = counts()
    r = await owner.lot_draft(farmer["id"])
    assert r.status_code == 201
    draft = r.json()
    preview = draft["preview"]
    assert draft["status"] == "awaiting_confirmation" and draft["can_confirm"]
    assert preview["stock_before"] == "0" and preview["stock_after"] == "40"
    assert preview["proposed_lot_ref"] == "L-0001"
    assert preview["journal_lines"] == [
        {"account": "farmer_payable", "party_ref": "F-101", "debit_paise": "20000", "credit_paise": "0"},
        {"account": "labour_payable", "party_ref": None, "debit_paise": "0", "credit_paise": "20000"},
    ]
    labour = next(c for c in preview["handling_charges"] if c["category"] == "labour")
    assert labour == {
        "category": "labour",
        "payer": "farmer",
        "basis": "per_unit",
        "quantity": "40",
        "rate_rupees": "5.00",
        "amount_paise": "20000",
    }
    assert preview["charge_snapshot"]["labour"]["rate_rupees"] == "5.00"
    # Nothing confirmed yet.
    assert counts()["lot"] == before["lot"] == 0
    assert (await owner.get("/api/lots")).json()["items"] == []

    r = await owner.confirm(draft)
    assert r.status_code == 200
    receipt = r.json()["receipt"]
    lot = receipt["result"]["lot"]
    assert receipt["short_ref"].startswith("R-") and receipt["kind"] == "lot_intake"
    assert lot["short_ref"] == "L-0001" and lot["received_quantity"] == "40" and lot["available_quantity"] == "40"
    assert lot["arrivals"][0]["receipt_ref"] == receipt["short_ref"]
    assert r.json()["draft"]["status"] == "committed"
    assert journal_rows() == [("farmer_payable", 20000, 0, "F-101"), ("labour_payable", 0, 20000, None)]
    bal = (await owner.get(f"/api/parties/{farmer['id']}/balances")).json()
    assert bal["balances"]["farmer_payable_paise"] == "-20000"
    assert bal["balances"]["farmer_advance_paise"] == "0"
    fetched = (await owner.get(f"/api/lots/{lot['id']}")).json()
    assert fetched["available_quantity"] == "40" and fetched["farmer"]["short_ref"] == "F-101"
    audits = superuser_sql("SELECT action FROM audit_event WHERE action LIKE 'draft.confirmed%'")
    assert ("draft.confirmed.lot_intake",) in audits
    assert superuser_sql(
        "SELECT kind, state FROM outbox WHERE payload->>'short_ref' = %s", (receipt["short_ref"],)
    ) == [("receipt", "pending")]


async def test_cancel_has_no_stock_or_journal_effect(owner: ApiClient, farmer: dict[str, Any]) -> None:
    before = counts()
    draft = (await owner.lot_draft(farmer["id"])).json()
    r = await owner.post(f"/api/drafts/{draft['id']}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "cancelled" and r.json()["can_confirm"] is False
    r = await owner.confirm(draft)
    assert r.status_code == 409 and r.json()["error"]["code"] == "draft_not_confirmable"
    after = counts()
    for table in (
        "lot",
        "arrival",
        "quantity_movement",
        "journal",
        "journal_line",
        "confirmation_receipt",
        "business_event",
        "outbox",
    ):
        assert after[table] == before[table], table


async def test_duplicate_confirm_same_key_returns_same_receipt(owner: ApiClient, farmer: dict[str, Any]) -> None:
    draft = (await owner.lot_draft(farmer["id"])).json()
    first = await owner.confirm(draft, key="confirm-key-0001")
    again = await owner.confirm(draft, key="confirm-key-0001")
    assert first.status_code == again.status_code == 200
    assert first.json()["receipt"] == again.json()["receipt"]
    other_key = await owner.confirm(draft, key="confirm-key-0002")
    assert other_key.json()["receipt"]["id"] == first.json()["receipt"]["id"]
    c = counts()
    assert c["quantity_movement"] == 1 and c["confirmation_receipt"] == 2  # party receipt + one lot receipt
    assert superuser_sql("SELECT count(*) FROM confirmation_receipt WHERE kind = 'lot_intake'")[0][0] == 1


@pytest.mark.parametrize("same_key", [True, False])
async def test_concurrent_confirms_yield_one_effect(owner: ApiClient, farmer: dict[str, Any], same_key: bool) -> None:
    draft = (await owner.lot_draft(farmer["id"])).json()
    keys = ["race-key-0001"] * 4 if same_key else [f"race-key-000{i}" for i in range(4)]
    results = await asyncio.gather(*(owner.confirm(draft, key=k) for k in keys))
    assert [r.status_code for r in results] == [200] * 4
    assert len({r.json()["receipt"]["id"] for r in results}) == 1
    assert superuser_sql("SELECT count(*) FROM quantity_movement")[0][0] == 1
    assert superuser_sql("SELECT count(*) FROM lot")[0][0] == 1
    assert superuser_sql("SELECT count(*) FROM confirmation_receipt WHERE kind = 'lot_intake'")[0][0] == 1
    assert superuser_sql("SELECT count(*) FROM journal_line WHERE account = 'labour_payable'")[0][0] == 1


async def test_idempotency_key_cannot_confirm_a_different_draft(owner: ApiClient, farmer: dict[str, Any]) -> None:
    d1 = (await owner.lot_draft(farmer["id"])).json()
    d2 = (await owner.lot_draft(farmer["id"])).json()
    assert (await owner.confirm(d1, key="shared-key-01")).status_code == 200
    r = await owner.confirm(d2, key="shared-key-01")
    assert r.status_code == 409 and r.json()["error"]["code"] == "idempotency_key_reused"
    assert superuser_sql("SELECT count(*) FROM lot")[0][0] == 1


async def test_stale_revision_and_hash_rejected(owner: ApiClient, farmer: dict[str, Any]) -> None:
    draft = (await owner.lot_draft(farmer["id"])).json()
    patched = (
        await owner.patch(f"/api/drafts/{draft['id']}", {"expected_revision": 1, "patch": {"quantity": "41"}})
    ).json()
    assert patched["revision"] == 2 and patched["preview"]["stock_after"] == "41"
    r = await owner.confirm(draft)
    assert r.status_code == 409 and r.json()["error"]["code"] == "stale_revision"
    r = await owner.confirm({**patched, "preview_hash": draft["preview_hash"]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "stale_revision"
    r = await owner.patch(f"/api/drafts/{draft['id']}", {"expected_revision": 1, "patch": {"quantity": "42"}})
    assert r.status_code == 409 and r.json()["error"]["code"] == "stale_revision"
    assert superuser_sql("SELECT count(*) FROM lot")[0][0] == 0
    ok = await owner.confirm(patched)
    assert ok.status_code == 200 and ok.json()["receipt"]["result"]["lot"]["received_quantity"] == "41"
    revisions = superuser_sql(
        "SELECT revision, status FROM draft_revision WHERE draft_id = %s ORDER BY revision", (draft["id"],)
    )
    assert revisions == [(1, "superseded"), (2, "committed")]


async def test_expired_draft_rejected_content_kept_and_refreshable(owner: ApiClient, farmer: dict[str, Any]) -> None:
    draft = (await owner.lot_draft(farmer["id"])).json()
    ttl = superuser_sql("SELECT extract(epoch FROM expires_at - created_at) FROM draft WHERE id = %s", (draft["id"],))
    assert 1799 <= float(ttl[0][0]) <= 1801
    superuser_sql("UPDATE draft SET expires_at = now() - interval '1 second' WHERE id = %s", (draft["id"],))
    r = await owner.confirm(draft)
    assert r.status_code == 409 and r.json()["error"]["code"] == "draft_expired"
    got = (await owner.get(f"/api/drafts/{draft['id']}")).json()
    assert got["status"] == "expired" and got["can_confirm"] is False and got["payload"]["quantity"] == "40"
    assert superuser_sql("SELECT count(*) FROM lot")[0][0] == 0
    refreshed = (await owner.patch(f"/api/drafts/{draft['id']}", {"expected_revision": 1, "patch": {}})).json()
    assert refreshed["status"] == "awaiting_confirmation" and refreshed["revision"] == 2
    assert (await owner.confirm(refreshed)).status_code == 200


async def test_revoked_membership_fails_at_confirm(
    owner: ApiClient, farmer: dict[str, Any], client_factory: Callable[..., ApiClient]
) -> None:
    staff = client_factory()
    invite = (await owner.post("/api/invites", {"phone": "+919800000002", "role_preset": "sales"})).json()
    await staff.login("+919800000002")
    assert (await staff.post(f"/api/invites/{invite['token']}/accept", ws=False)).status_code == 200
    staff.ws = owner.ws
    draft = (await staff.lot_draft(farmer["id"])).json()
    assert draft["can_confirm"]
    members = (await owner.get(f"/api/workspaces/{owner.ws}/memberships")).json()["items"]
    staff_member = next(m for m in members if m["role_preset"] == "sales")
    r = await owner.patch(f"/api/memberships/{staff_member['membership_id']}", {"status": "revoked"})
    assert r.status_code == 200 and r.json()["status"] == "revoked"
    r = await staff.confirm(draft)
    assert r.status_code == 404
    assert superuser_sql("SELECT count(*) FROM lot")[0][0] == 0
    assert (await staff.get("/api/lots")).status_code == 404


async def test_other_member_cannot_read_or_confirm_someone_elses_draft(
    owner: ApiClient, farmer: dict[str, Any], client_factory: Callable[..., ApiClient]
) -> None:
    staff = client_factory()
    invite = (await owner.post("/api/invites", {"phone": "+919800000003", "role_preset": "payments"})).json()
    await staff.login("+919800000003")
    await staff.post(f"/api/invites/{invite['token']}/accept", ws=False)
    staff.ws = owner.ws
    draft = (await owner.lot_draft(farmer["id"])).json()
    assert (await staff.get(f"/api/drafts/{draft['id']}")).status_code == 404
    assert (await staff.confirm(draft)).status_code == 404
    assert superuser_sql("SELECT count(*) FROM lot")[0][0] == 0


async def test_capability_checked(owner: ApiClient, client_factory: Callable[..., ApiClient]) -> None:
    staff = client_factory()
    invite = (await owner.post("/api/invites", {"phone": "+919800000004", "role_preset": "sales"})).json()
    await staff.login("+919800000004")
    await staff.post(f"/api/invites/{invite['token']}/accept", ws=False)
    staff.ws = owner.ws
    party = await owner.create_party("Salim", ["buyer"], description="Shop 4")
    r = await staff.post(
        "/api/opening-balances/drafts",
        {
            "party_id": party["id"],
            "kind": "buyer_receivable",
            "amount_paise": "1000",
            "effective_date": "2026-01-01",
            "source_note": "old book",
        },
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"
    r = await staff.patch(
        f"/api/workspaces/{owner.ws}/settings", {"expected_settings_version": 1, "business_name": "X"}
    )
    assert r.status_code == 403


async def test_settings_change_refreshes_preview_and_keeps_old_snapshots(
    owner: ApiClient, farmer: dict[str, Any]
) -> None:
    old_lot = await owner.create_lot(farmer["id"])
    draft = (await owner.lot_draft(farmer["id"])).json()
    labour = {**CHARGES["labour"], "rate_rupees": "6.00"}
    r = await owner.patch(
        f"/api/workspaces/{owner.ws}/settings", {"expected_settings_version": 1, "charges": {"labour": labour}}
    )
    assert r.status_code == 200 and r.json()["settings_version"] == 2
    r = await owner.confirm(draft)
    assert r.status_code == 409 and r.json()["error"]["code"] == "preview_changed"
    fresh = r.json()["error"]["details"]["draft"]
    assert fresh["revision"] == 2 and fresh["preview_hash"] != draft["preview_hash"]
    assert fresh["preview"]["journal_lines"][0]["debit_paise"] == "24000"
    assert superuser_sql("SELECT count(*) FROM lot")[0][0] == 1
    lot = (await owner.confirm(fresh)).json()["receipt"]["result"]["lot"]
    assert lot["charge_snapshot"]["labour"]["rate_rupees"] == "6.00"
    assert lot["charge_snapshot"]["settings_version"] == 2
    unchanged = (await owner.get(f"/api/lots/{old_lot['id']}")).json()
    assert unchanged["charge_snapshot"]["labour"]["rate_rupees"] == "5.00"
    assert superuser_sql("SELECT sum(credit_paise) FROM journal_line WHERE account = 'labour_payable'")[0][0] == 44000


async def test_workspace_mismatch(owner: ApiClient, farmer: dict[str, Any]) -> None:
    first_ws = owner.ws
    second = await owner.create_workspace("Second Shop")
    owner.ws = first_ws
    draft = (await owner.lot_draft(farmer["id"])).json()
    r = await owner.confirm(draft, ws=second["id"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "workspace_mismatch"
    r = await owner.get(f"/api/drafts/{draft['id']}", ws=second["id"])
    assert r.status_code == 409
    assert superuser_sql("SELECT count(*) FROM lot")[0][0] == 0
    assert (await owner.confirm(draft, ws=first_ws)).status_code == 200


# S1-08 -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("quantity", "unit", "ok"),
    [
        ("40", "crate", True),
        ("40.5", "crate", False),
        ("40.0", "peti", True),
        ("3", "bag", True),
        ("12.345", "kg", True),
        ("12.3456", "kg", False),
        ("2.5", "quintal", True),
        ("0", "kg", False),
        ("-1", "crate", False),
        ("1e3", "kg", False),
        ("forty", "crate", False),
        ("40", "box", False),
    ],
)
async def test_quantity_rules(owner: ApiClient, farmer: dict[str, Any], quantity: str, unit: str, ok: bool) -> None:
    fields = {"quantity": quantity, "unit": unit}
    if unit not in ("crate",):
        fields["labour_flat_paise"] = "0"
    r = await owner.lot_draft(farmer["id"], **fields)
    if ok:
        assert r.status_code == 201, r.text
        assert r.json()["preview"]["unit"] == unit
        assert r.json()["preview"]["quantity"] == format(Decimal(quantity).normalize(), "f")
    else:
        assert r.status_code == 422, r.text
        fields_err = r.json()["error"]["details"]["fields"]
        assert "quantity" in fields_err or "unit" in fields_err


async def test_numeric_quantity_not_accepted_as_json_number(owner: ApiClient, farmer: dict[str, Any]) -> None:
    r = await owner.lot_draft(farmer["id"], quantity=40)
    assert r.status_code == 422


async def test_labour_unit_mismatch_blocks_without_conversion(owner: ApiClient, farmer: dict[str, Any]) -> None:
    draft = (await owner.lot_draft(farmer["id"], quantity="250.5", unit="kg")).json()
    assert draft["status"] == "blocked" and draft["preview"]["missing_fields"] == ["labour_flat_paise"]
    assert any("No conversion" in w for w in draft["preview"]["warnings"])
    assert all(c["category"] != "labour" for c in draft["preview"]["handling_charges"])
    r = await owner.confirm(draft)
    assert r.status_code == 409 and r.json()["error"]["code"] == "draft_not_confirmable"
    assert r.json()["error"]["details"]["missing_fields"] == ["labour_flat_paise"]
    patched = (
        await owner.patch(
            f"/api/drafts/{draft['id']}", {"expected_revision": 1, "patch": {"labour_flat_paise": "15000"}}
        )
    ).json()
    assert patched["can_confirm"]
    await owner.confirm(patched)
    assert journal_rows() == [("farmer_payable", 15000, 0, "F-101"), ("labour_payable", 0, 15000, None)]


async def test_transport_required_when_per_lot_confirmed(owner: ApiClient, farmer: dict[str, Any]) -> None:
    body = {
        "farmer_id": farmer["id"],
        "crop": "Onion",
        "quantity": "10",
        "unit": "bag",
        "advance_context": {"kind": "none"},
        "labour_flat_paise": "0",
    }
    draft = (await owner.post("/api/lots/drafts", body)).json()
    assert draft["status"] == "blocked" and "transport_paise" in draft["preview"]["missing_fields"]
    patched = (
        await owner.patch(f"/api/drafts/{draft['id']}", {"expected_revision": 1, "patch": {"transport_paise": "5000"}})
    ).json()
    assert patched["status"] == "awaiting_confirmation"
    await owner.confirm(patched)
    assert ("transport_payable", 0, 5000, None) in journal_rows()
    assert ("farmer_payable", 5000, 0, "F-101") in journal_rows()


async def test_charge_not_configured_rejects_amount(client_factory: Callable[..., ApiClient]) -> None:
    c = client_factory()
    await c.login("+919800000010")
    await c.create_workspace(charges={**CHARGES, "transport": {"basis": "none"}, "labour": {"basis": "none"}})
    f = await c.create_party("Ramesh", ["farmer"], locality="Baldi")
    r = await c.lot_draft(f["id"], transport_paise="500")
    assert r.status_code == 422 and "transport_paise" in r.json()["error"]["details"]["fields"]


# S1-09 -------------------------------------------------------------------------------------------------------------


async def test_zero_charges_no_advance_is_stock_only(client_factory: Callable[..., ApiClient]) -> None:
    c = client_factory()
    await c.login("+919800000011")
    await c.create_workspace(charges={**CHARGES, "transport": {"basis": "none"}, "labour": {"basis": "none"}})
    f = await c.create_party("Ramesh", ["farmer"], locality="Baldi")
    draft = (await c.lot_draft(f["id"], transport_paise=None)).json()
    assert draft["preview"]["journal_lines"] == [] and draft["can_confirm"]
    lot = (await c.confirm(draft)).json()["receipt"]["result"]["lot"]
    assert lot["available_quantity"] == "40"
    assert superuser_sql("SELECT count(*) FROM journal")[0][0] == 0
    assert superuser_sql("SELECT count(*) FROM business_event WHERE kind = 'lot_intake'")[0][0] == 1
    assert superuser_sql("SELECT count(*) FROM quantity_movement")[0][0] == 1


async def test_declared_zero_transport_posts_nothing_for_it(owner: ApiClient, farmer: dict[str, Any]) -> None:
    await owner.create_lot(farmer["id"], transport_paise="0")
    assert superuser_sql("SELECT count(*) FROM journal_line WHERE account = 'transport_payable'")[0][0] == 0
    assert superuser_sql("SELECT amount_paise, posted FROM lot_charge WHERE category = 'transport'") == [(0, False)]


async def test_new_cash_advance_posts_once(owner: ApiClient, farmer: dict[str, Any]) -> None:
    draft = (await owner.lot_draft(farmer["id"], advance_context={"kind": "new_cash"})).json()
    assert draft["status"] == "blocked" and draft["preview"]["missing_fields"] == ["advance_context.amount_paise"]
    patched = (
        await owner.patch(
            f"/api/drafts/{draft['id']}",
            {"expected_revision": 1, "patch": {"advance_context": {"kind": "new_cash", "amount_paise": "200000"}}},
        )
    ).json()
    await owner.confirm(patched)
    rows = journal_rows()
    assert ("farmer_advance_receivable", 200000, 0, "F-101") in rows and ("cash", 0, 200000, None) in rows
    bal = (await owner.get(f"/api/parties/{farmer['id']}/balances")).json()["balances"]
    assert bal["farmer_advance_paise"] == "200000"
    assert superuser_sql("SELECT source, amount_paise FROM advance") == [("new_cash", 200000)]


async def test_repeated_intent_distinct_drafts_and_existing_advance_never_posts(
    owner: ApiClient, farmer: dict[str, Any]
) -> None:
    intent = {"advance_context": {"kind": "existing", "amount_paise": "200000"}}
    first = await owner.create_lot(farmer["id"], **intent)
    second = await owner.create_lot(farmer["id"], **intent)
    assert first["id"] != second["id"] and {first["short_ref"], second["short_ref"]} == {"L-0001", "L-0002"}
    assert superuser_sql("SELECT count(*) FROM quantity_movement")[0][0] == 2
    assert (
        superuser_sql("SELECT count(*) FROM journal_line WHERE account IN ('farmer_advance_receivable', 'cash')")[0][0]
        == 0
    )
    assert superuser_sql("SELECT count(*) FROM advance")[0][0] == 0
    bal = (await owner.get(f"/api/parties/{farmer['id']}/balances")).json()["balances"]
    assert bal["farmer_advance_paise"] == "0" and bal["farmer_payable_paise"] == "-40000"


async def test_additional_arrival_is_separate_movement(owner: ApiClient, farmer: dict[str, Any]) -> None:
    lot = await owner.create_lot(farmer["id"])
    r = await owner.post(f"/api/lots/{lot['id']}/arrivals/drafts", {"quantity": "20", "transport_paise": "1500"})
    assert r.status_code == 201
    draft = r.json()
    assert draft["kind"] == "lot_arrival"
    assert draft["preview"]["stock_before"] == "40" and draft["preview"]["stock_after"] == "60"
    labour = next(c for c in draft["preview"]["handling_charges"] if c["category"] == "labour")
    assert labour["amount_paise"] == "10000" and labour["quantity"] == "20"
    assert (await owner.get(f"/api/lots/{lot['id']}")).json()["available_quantity"] == "40"
    updated = (await owner.confirm(draft)).json()["receipt"]["result"]["lot"]
    assert updated["id"] == lot["id"]
    assert updated["received_quantity"] == "60" and updated["available_quantity"] == "60"
    assert [a["quantity"] for a in updated["arrivals"]] == ["40", "20"]
    assert len({a["receipt_ref"] for a in updated["arrivals"]}) == 2
    assert superuser_sql("SELECT quantity FROM arrival ORDER BY confirmed_at")[0][0] == 40
    assert superuser_sql("SELECT sum(credit_paise) FROM journal_line WHERE account = 'labour_payable'")[0][0] == 30000
    assert superuser_sql("SELECT sum(credit_paise) FROM journal_line WHERE account = 'transport_payable'")[0][0] == 1500
    r = await owner.post(f"/api/lots/{lot['id']}/arrivals/drafts", {"quantity": "2.5", "transport_paise": "0"})
    assert r.status_code == 422


async def test_arrival_stock_change_refreshes_preview(owner: ApiClient, farmer: dict[str, Any]) -> None:
    lot = await owner.create_lot(farmer["id"])
    d1 = (await owner.post(f"/api/lots/{lot['id']}/arrivals/drafts", {"quantity": "5", "transport_paise": "0"})).json()
    d2 = (await owner.post(f"/api/lots/{lot['id']}/arrivals/drafts", {"quantity": "7", "transport_paise": "0"})).json()
    assert (await owner.confirm(d1)).status_code == 200
    r = await owner.confirm(d2)
    assert r.status_code == 409 and r.json()["error"]["code"] == "preview_changed"
    fresh = r.json()["error"]["details"]["draft"]
    assert fresh["preview"]["stock_before"] == "45" and fresh["preview"]["stock_after"] == "52"
    assert (await owner.confirm(fresh)).json()["receipt"]["result"]["lot"]["available_quantity"] == "52"


async def test_buyer_borne_labour_kept_on_lot_not_posted(client_factory: Callable[..., ApiClient]) -> None:
    c = client_factory()
    await c.login("+919800000012")
    await c.create_workspace(charges={**CHARGES, "labour": {**CHARGES["labour"], "payer": "buyer"}})
    f = await c.create_party("Ramesh", ["farmer"], locality="Baldi")
    draft = (await c.lot_draft(f["id"])).json()
    assert draft["preview"]["journal_lines"] == []
    assert any("charged at sale" in w for w in draft["preview"]["warnings"])
    await c.confirm(draft)
    assert superuser_sql("SELECT payer, amount_paise, posted FROM lot_charge WHERE category = 'labour'") == [
        ("buyer", 20000, False)
    ]
    assert superuser_sql("SELECT count(*) FROM journal")[0][0] == 0


async def test_lot_search_and_status_filter(owner: ApiClient, farmer: dict[str, Any]) -> None:
    await owner.create_lot(farmer["id"], crop="Tomato")
    await owner.create_lot(farmer["id"], crop="Onion")
    items = (await owner.get("/api/lots", params={"q": "onion"})).json()["items"]
    assert [i["crop"] for i in items] == ["Onion"]
    assert len((await owner.get("/api/lots", params={"q": "ramesh"})).json()["items"]) == 2
    assert len((await owner.get("/api/lots", params={"status": "open"})).json()["items"]) == 2
    assert (await owner.get("/api/lots", params={"status": "closed"})).json()["items"] == []


async def test_receipt_outbox_delivered_by_worker(owner: ApiClient, farmer: dict[str, Any], app: Any) -> None:
    await owner.create_lot(farmer["id"])
    assert superuser_sql("SELECT count(*) FROM outbox WHERE state = 'pending'")[0][0] == 2
    worker = Worker(app.state.engine, app.state.settings, worker_id="w-test")
    assert await worker.drain() == 2
    assert superuser_sql("SELECT count(*) FROM outbox WHERE state = 'delivered_internal'")[0][0] == 2
    assert superuser_sql("SELECT state, attempts FROM job ORDER BY created_at") == [("done", 1), ("done", 1)]
    assert await worker.drain() == 0
