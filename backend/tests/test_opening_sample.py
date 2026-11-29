"""Opening balances (S1-09) and sample/real separation (S1-03, S1-10)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from tests.conftest import ApiClient, superuser_sql


async def _opening(owner: ApiClient, party_id: str, kind: str, amount: str, **over: Any) -> Any:
    body = {
        "party_id": party_id,
        "kind": kind,
        "amount_paise": amount,
        "effective_date": "2026-11-01",
        "source_note": "Old khata book page 12",
    }
    body.update(over)
    return await owner.post("/api/opening-balances/drafts", body)


async def test_opening_entries_balance_against_control(owner: ApiClient, farmer: dict[str, Any]) -> None:
    buyer = await owner.create_party("Salim", ["buyer"], description="Shop 4")
    bal = (await owner.get(f"/api/parties/{buyer['id']}/balances")).json()
    assert bal["opening_status"] == "unknown"

    d = (await _opening(owner, buyer["id"], "buyer_receivable", "500000")).json()
    assert d["preview"]["journal_lines"] == [
        {"account": "buyer_receivable", "party_ref": "B-001", "debit_paise": "500000", "credit_paise": "0"},
        {"account": "opening_balance_control", "party_ref": None, "debit_paise": "0", "credit_paise": "500000"},
    ]
    receipt = (await owner.confirm(d)).json()["receipt"]
    assert receipt["result"]["opening_balance"]["effective_date"] == "2026-11-01"
    await owner.confirm((await _opening(owner, farmer["id"], "farmer_advance", "200000")).json())
    await owner.confirm((await _opening(owner, farmer["id"], "farmer_payable", "75000")).json())

    rows = superuser_sql(
        "SELECT account, sum(debit_paise), sum(credit_paise) FROM journal_line GROUP BY account ORDER BY account"
    )
    assert rows == [
        ("buyer_receivable", 500000, 0),
        ("farmer_advance_receivable", 200000, 0),
        ("farmer_payable", 0, 75000),
        ("opening_balance_control", 75000, 700000),
    ]
    assert (
        superuser_sql(
            "SELECT count(*) FROM journal_line WHERE account IN ('cash', 'upi', 'bank', 'commission_income')"
        )[0][0]
        == 0
    )
    effective = superuser_sql("SELECT DISTINCT effective_date FROM journal")
    assert effective == [(date(2026, 11, 1),)]
    b = (await owner.get(f"/api/parties/{buyer['id']}/balances")).json()
    assert b["balances"]["buyer_receivable_paise"] == "500000" and b["opening_status"] == "known"
    f = (await owner.get(f"/api/parties/{farmer['id']}/balances")).json()
    assert f["balances"]["farmer_advance_paise"] == "200000"
    assert f["balances"]["farmer_payable_paise"] == "75000"
    assert superuser_sql("SELECT source, amount_paise FROM advance") == [("opening", 200000)]


async def test_opening_validation(owner: ApiClient, farmer: dict[str, Any]) -> None:
    future = (date.today() + timedelta(days=3)).isoformat()
    cases = [
        ({"amount_paise": "0"}, "amount_paise"),
        ({"amount_paise": "12.5"}, "amount_paise"),
        ({"effective_date": future}, "effective_date"),
        ({"effective_date": "01-11-2026"}, "effective_date"),
        ({"source_note": ""}, "source_note"),
    ]
    for over, field in cases:
        r = await _opening(owner, farmer["id"], "farmer_advance", "1000", **over)
        assert r.status_code == 422, over
        assert field in r.json()["error"]["details"]["fields"]
    r = await _opening(owner, farmer["id"], "buyer_receivable", "1000")
    assert r.status_code == 422 and "party_id" in r.json()["error"]["details"]["fields"]


async def test_opening_none_marker(owner: ApiClient, farmer: dict[str, Any]) -> None:
    r = await owner.post("/api/opening-balances/none", {"party_id": farmer["id"]})
    assert r.status_code == 200
    assert r.json()["opening_status"] == "known"
    assert set(r.json()["balances"].values()) == {"0"}
    assert superuser_sql("SELECT count(*) FROM journal")[0][0] == 0
    assert superuser_sql("SELECT count(*) FROM audit_event WHERE action = 'opening_balance.marked_none'")[0][0] == 1


async def test_sample_session_is_isolated_and_labelled(
    owner: ApiClient, farmer: dict[str, Any], client_factory: Callable[..., ApiClient]
) -> None:
    sample = client_factory()
    r = await sample.post("/api/sample/session", ws=False)
    assert r.status_code == 200
    me = r.json()
    assert me["user"]["is_sample"] is True and me["user"]["phone_masked"] is None
    assert len(me["memberships"]) == 1
    sample_ws = me["memberships"][0]
    assert sample_ws["is_sample"] is True and sample_ws["workspace_name"] == "Sample Mandi Traders (fictional)"
    sample.ws = sample_ws["workspace_id"]
    ws = (await sample.get(f"/api/workspaces/{sample.ws}")).json()
    assert ws["is_sample"] is True and ws["charges"]["labour"]["rate_rupees"] == "5.00"
    parties = (await sample.get("/api/parties")).json()["items"]
    assert {p["display_name"] for p in parties} == {"Ramesh Kumar", "Suresh Patel", "Salim Traders"}

    # Sample uses the same validation/posting services.
    ramesh = next(p for p in parties if p["display_name"] == "Ramesh Kumar")
    lot = await sample.create_lot(ramesh["id"])
    assert lot["available_quantity"] == "40"

    # Sample cannot reach the real business, and the real owner cannot reach the sample one.
    assert (await sample.get(f"/api/workspaces/{owner.ws}")).status_code == 404
    assert (await sample.get("/api/parties", ws=owner.ws)).status_code == 404
    assert (await sample.get(f"/api/parties/{farmer['id']}")).status_code == 404
    assert (await owner.get(f"/api/workspaces/{sample.ws}")).status_code == 404
    assert (await owner.get(f"/api/lots/{lot['id']}", ws=sample.ws)).status_code == 404
    r = await sample.post("/api/workspaces", {"business_name": "Real?"}, ws=False)
    assert r.status_code == 403
    assert superuser_sql("SELECT count(*) FROM workspace WHERE is_sample")[0][0] == 1


async def test_sample_user_never_resolves_real_membership_even_if_row_exists(
    owner: ApiClient, client_factory: Callable[..., ApiClient]
) -> None:
    sample = client_factory()
    me = (await sample.post("/api/sample/session", ws=False)).json()
    superuser_sql(
        "INSERT INTO membership (workspace_id, id, user_id, role_preset, capabilities, status) "
        "VALUES (%s, gen_random_uuid(), %s, 'owner', ARRAY['manage_parties'], 'active')",
        (owner.ws, me["user"]["id"]),
    )
    assert (await sample.get(f"/api/workspaces/{owner.ws}")).status_code == 404
    assert (await sample.get("/api/parties", ws=owner.ws)).status_code == 404
    names = [m["workspace_name"] for m in (await sample.get("/api/auth/me")).json()["memberships"]]
    assert names == ["Sample Mandi Traders (fictional)"]


async def test_real_user_never_resolves_sample_membership(client_factory: Callable[..., ApiClient]) -> None:
    sample = client_factory()
    sample_ws = (await sample.post("/api/sample/session", ws=False)).json()["memberships"][0]["workspace_id"]
    real = client_factory()
    me = await real.login("+919812340000")
    superuser_sql(
        "INSERT INTO membership (workspace_id, id, user_id, role_preset, capabilities, status) "
        "VALUES (%s, gen_random_uuid(), %s, 'owner', ARRAY['manage_parties'], 'active')",
        (sample_ws, me["user"]["id"]),
    )
    assert (await real.get(f"/api/workspaces/{sample_ws}")).status_code == 404
    assert (await real.get("/api/auth/me")).json()["memberships"] == []


async def test_each_sample_session_is_fresh_and_rate_limited(
    app_factory: Callable[..., Any], client_factory: Callable[..., ApiClient]
) -> None:
    app = app_factory(sample_ip_hourly_limit=2)
    a, b, c = (client_factory(app, ip="192.0.2.50") for _ in range(3))
    ws_a = (await a.post("/api/sample/session", ws=False)).json()["memberships"][0]["workspace_id"]
    ws_b = (await b.post("/api/sample/session", ws=False)).json()["memberships"][0]["workspace_id"]
    assert ws_a != ws_b
    assert (await a.get(f"/api/workspaces/{ws_b}")).status_code == 404
    r = await c.post("/api/sample/session", ws=False)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"


async def test_production_cookies_are_secure(
    app_factory: Callable[..., Any], client_factory: Callable[..., ApiClient]
) -> None:
    from pydantic import SecretStr

    app = app_factory(app_env="production", app_secret=SecretStr("s" * 48), sms_otp_provider="")
    c = client_factory(app, base_url="https://testserver")
    r = await c.http.get("/api/config")
    assert "secure" in r.headers["set-cookie"].lower()
    r = await c.post("/api/sample/session", ws=False)
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "ts_session=" in cookie and "secure" in cookie and "httponly" in cookie
