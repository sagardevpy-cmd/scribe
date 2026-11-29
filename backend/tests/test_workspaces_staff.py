from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from app.identity import token_hash
from tests.conftest import CHARGES, ApiClient, superuser_sql


def _body(**over: Any) -> dict[str, Any]:
    body = {
        "business_name": "Sharma Traders",
        "mandi_city": "Azadpur, Delhi",
        "shop_ref": None,
        "configuration": "commission_agent",
        "preferred_language": "hi",
        "day_close_reminder_time": "20:00",
        "charges": CHARGES,
    }
    body.update(over)
    return body


async def test_create_workspace_requires_login(client: ApiClient) -> None:
    r = await client.post("/api/workspaces", _body(), ws=False)
    assert r.status_code == 401


async def test_create_workspace_owner_membership(client: ApiClient) -> None:
    await client.login("+919812345678")
    r = await client.post("/api/workspaces", _body(), ws=False)
    assert r.status_code == 201
    ws = r.json()
    assert ws["timezone"] == "Asia/Kolkata" and ws["setup_status"] == "active" and ws["is_sample"] is False
    assert ws["settings_version"] == 1 and ws["charges"] == CHARGES | {"labour": CHARGES["labour"]}
    assert ws["day_close_reminder_time"] == "20:00"
    me = (await client.get("/api/auth/me")).json()
    assert me["memberships"][0]["workspace_id"] == ws["id"]
    assert me["memberships"][0]["role_preset"] == "owner"
    assert "manage_settings" in me["memberships"][0]["capabilities"]
    assert (await client.get(f"/api/workspaces/{ws['id']}")).json()["business_name"] == "Sharma Traders"


@pytest.mark.parametrize(
    ("charges", "field"),
    [
        ({"labour": CHARGES["labour"], "transport": CHARGES["transport"]}, "charges.commission"),
        (
            {**CHARGES, "commission": {"payer": "farmer", "farmer_percent": "6", "buyer_percent": "1"}},
            "charges.commission.buyer_percent",
        ),
        (
            {**CHARGES, "commission": {"payer": "none", "farmer_percent": "2", "buyer_percent": "0"}},
            "charges.commission.farmer_percent",
        ),
        ({**CHARGES, "commission": {"payer": "farmer", "farmer_percent": "6"}}, "charges.commission.buyer_percent"),
        (
            {**CHARGES, "commission": {"payer": "farmer", "farmer_percent": "101", "buyer_percent": "0"}},
            "charges.commission.farmer_percent",
        ),
        ({**CHARGES, "labour": {"basis": "per_unit", "payer": "farmer", "rate_rupees": "5.00"}}, "charges.labour.unit"),
        (
            {**CHARGES, "labour": {"basis": "per_unit", "payer": "farmer", "rate_rupees": "5.001", "unit": "crate"}},
            "charges.labour.rate_rupees",
        ),
        ({**CHARGES, "labour": {"basis": "per_unit", "rate_rupees": "5", "unit": "crate"}}, "charges.labour.payer"),
        ({**CHARGES, "transport": {"basis": "per_lot_confirmed"}}, "charges.transport.payer"),
        ({**CHARGES, "transport": {"basis": "sometimes", "payer": "farmer"}}, "charges.transport.basis"),
        ({**CHARGES, "extra": {}}, "charges.extra"),
    ],
)
async def test_charges_must_be_explicit_and_consistent(client: ApiClient, charges: dict, field: str) -> None:
    await client.login("+919812345678")
    r = await client.post("/api/workspaces", _body(charges=charges), ws=False)
    assert r.status_code == 422, r.text
    assert field in r.json()["error"]["details"]["fields"]
    assert superuser_sql("SELECT count(*) FROM workspace")[0][0] == 0


async def test_explicit_zero_and_none_choices_accepted(client: ApiClient) -> None:
    await client.login("+919812345678")
    charges = {
        "commission": {"payer": "none", "farmer_percent": "0", "buyer_percent": "0"},
        "labour": {"basis": "none"},
        "transport": {"basis": "none"},
    }
    r = await client.post("/api/workspaces", _body(charges=charges, configuration="independent_broker"), ws=False)
    assert r.status_code == 201
    assert r.json()["charges"]["labour"] == {"basis": "none", "payer": None, "rate_rupees": None, "unit": None}
    both = {**charges, "commission": {"payer": "both", "farmer_percent": "6", "buyer_percent": "1.5"}}
    assert (await client.post("/api/workspaces", _body(charges=both), ws=False)).status_code == 201


async def test_other_fields_validated(client: ApiClient) -> None:
    await client.login("+919812345678")
    r = await client.post(
        "/api/workspaces",
        _body(business_name="", preferred_language="fr", configuration="trader", day_close_reminder_time="8pm"),
        ws=False,
    )
    fields = r.json()["error"]["details"]["fields"]
    assert {"business_name", "preferred_language", "configuration", "day_close_reminder_time"} <= set(fields)


async def test_settings_patch_versioned_and_audited(owner: ApiClient) -> None:
    r = await owner.patch(
        f"/api/workspaces/{owner.ws}/settings",
        {"expected_settings_version": 1, "business_name": "Sharma & Sons", "shop_ref": "A-12"},
    )
    assert r.status_code == 200 and r.json()["settings_version"] == 2 and r.json()["shop_ref"] == "A-12"
    stale = await owner.patch(
        f"/api/workspaces/{owner.ws}/settings", {"expected_settings_version": 1, "business_name": "Other"}
    )
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "stale_revision"
    bad = await owner.patch(
        f"/api/workspaces/{owner.ws}/settings",
        {"expected_settings_version": 2, "charges": {"labour": {"basis": "per_unit"}}},
    )
    assert bad.status_code == 422
    blocked = await owner.patch(
        f"/api/workspaces/{owner.ws}/settings", {"expected_settings_version": 2, "configuration": "independent_broker"}
    )
    assert blocked.status_code == 422
    audit = superuser_sql(
        "SELECT before->>'business_name', after->>'business_name' FROM audit_event "
        "WHERE action = 'workspace.settings_updated'"
    )
    assert audit == [("Sharma Traders", "Sharma & Sons")]


async def test_invite_bound_to_intended_phone(owner: ApiClient, client_factory: Callable[..., ApiClient]) -> None:
    r = await owner.post("/api/invites", {"phone": "+919800000002", "role_preset": "sales"})
    assert r.status_code == 201
    invite = r.json()
    assert invite["invite_url"].endswith(invite["token"])
    assert superuser_sql("SELECT token_hash FROM invite") == [(token_hash(invite["token"]),)]

    stranger = client_factory()
    await stranger.login("+919800000099")
    assert (await stranger.post(f"/api/invites/{invite['token']}/accept", ws=False)).status_code == 404
    sample = client_factory()
    await sample.post("/api/sample/session", ws=False)
    assert (await sample.post(f"/api/invites/{invite['token']}/accept", ws=False)).status_code == 404

    staff = client_factory()
    await staff.login("+919800000002")
    r = await staff.post(f"/api/invites/{invite['token']}/accept", ws=False)
    assert r.status_code == 200
    membership = r.json()["memberships"][0]
    assert membership["workspace_id"] == owner.ws and membership["role_preset"] == "sales"
    assert sorted(membership["capabilities"]) == ["manage_parties", "record_arrivals", "record_sales"]
    assert (await staff.post(f"/api/invites/{invite['token']}/accept", ws=False)).status_code == 404


async def test_expired_invite_rejected(owner: ApiClient, client_factory: Callable[..., ApiClient]) -> None:
    invite = (await owner.post("/api/invites", {"phone": "+919800000002", "role_preset": "payments"})).json()
    superuser_sql("UPDATE invite SET expires_at = now() - interval '1 second'")
    staff = client_factory()
    await staff.login("+919800000002")
    assert (await staff.post(f"/api/invites/{invite['token']}/accept", ws=False)).status_code == 404
    assert (await staff.get("/api/auth/me")).json()["memberships"] == []


async def test_staff_presets_capabilities_and_last_owner(
    owner: ApiClient, client_factory: Callable[..., ApiClient]
) -> None:
    staff = client_factory()
    invite = (await owner.post("/api/invites", {"phone": "+919800000005", "role_preset": "sales"})).json()
    await staff.login("+919800000005")
    await staff.post(f"/api/invites/{invite['token']}/accept", ws=False)
    staff.ws = owner.ws
    assert (await staff.get(f"/api/workspaces/{owner.ws}/memberships")).status_code == 403
    assert (await staff.post("/api/invites", {"phone": "+919800000006", "role_preset": "owner"})).status_code == 403
    items = (await owner.get(f"/api/workspaces/{owner.ws}/memberships")).json()["items"]
    assert len(items) == 2 and {i["role_preset"] for i in items} == {"owner", "sales"}
    assert all(i["user"]["phone_masked"].startswith("+91******") for i in items)
    owner_m = next(i for i in items if i["role_preset"] == "owner")
    staff_m = next(i for i in items if i["role_preset"] == "sales")
    r = await owner.patch(f"/api/memberships/{owner_m['membership_id']}", {"status": "revoked"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "last_owner"
    r = await owner.patch(f"/api/memberships/{owner_m['membership_id']}", {"role_preset": "sales"})
    assert r.status_code == 409
    r = await owner.patch(f"/api/memberships/{staff_m['membership_id']}", {"role_preset": "trusted"})
    assert r.status_code == 200 and r.json()["role_preset"] == "trusted"
    me = (await staff.get("/api/auth/me")).json()["memberships"][0]
    assert "amend_finalised" in me["capabilities"] and "close_day" not in me["capabilities"]
    r = await owner.patch(f"/api/memberships/{staff_m['membership_id']}", {"status": "revoked"})
    assert r.status_code == 200
    assert (await staff.get(f"/api/workspaces/{owner.ws}")).status_code == 404
    assert (await staff.get("/api/auth/me")).json()["memberships"] == []
    assert superuser_sql("SELECT count(*) FROM audit_event WHERE action = 'membership.updated'")[0][0] == 2


async def test_workspace_header_required_and_validated(owner: ApiClient) -> None:
    r = await owner.get("/api/parties", ws=False)
    assert r.status_code == 422 and "X-Workspace-Id" in r.json()["error"]["details"]["fields"]
    r = await owner.get("/api/parties", ws="not-a-uuid")
    assert r.status_code == 422
    r = await owner.get("/api/parties", ws="00000000-0000-0000-0000-000000000000")
    assert r.status_code == 404
