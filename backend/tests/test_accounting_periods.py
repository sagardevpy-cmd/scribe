"""POL-07 explicit conversions, C-10 remaining stock on receipts, D-15 / scenario 7 prior-period corrections."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from app.domain.values import today_kolkata
from tests.conftest import ApiClient, superuser_sql
from tests.money_helpers import all_journals_balanced, balances, confirm_ok, draft_ok, sale


def _body(lot: dict, buyer: dict, **kw: Any) -> dict[str, Any]:
    return {
        "lot_id": lot["id"],
        "buyer_id": buyer["id"],
        "quantity": "2",
        "rate_rupees": "15",
        "payment_mode": "credit",
        **kw,
    }


async def test_pol07_only_recorded_conversions_price_a_sale(
    owner: ApiClient, farmer: dict[str, Any], client_factory: Any
) -> None:
    buyer = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    lot = await owner.create_lot(farmer["id"])
    r = await owner.post("/api/sales/drafts", _body(lot, buyer, price_unit="kg"))
    assert r.status_code == 422 and "No conversion is guessed" in r.json()["error"]["details"]["fields"]["price_unit"]

    bad = await owner.post("/api/unit-conversions", {"from_unit": "crate", "to_unit": "kg", "factor": "20.5"})
    assert bad.status_code == 422 and "provenance" in bad.json()["error"]["details"]["fields"]
    r = await owner.post(
        "/api/unit-conversions",
        {"from_unit": "crate", "to_unit": "kg", "factor": "20.5", "provenance": "weighed 5 crates, 2026-11-29"},
    )
    assert r.status_code == 201, r.text
    conv = r.json()
    assert (conv["factor"], conv["version"]) == ("20.5", 1)
    assert superuser_sql("SELECT count(*) FROM audit_event WHERE action = 'unit_conversion.recorded'") == [(1,)]

    d = await draft_ok(owner, "/api/sales/drafts", _body(lot, buyer, price_unit="kg"))
    p = d["preview"]
    # 2 crates x 20.5 kg/crate x Rs 15/kg = Rs 615.00
    assert p["gross_paise"] == "61500" and p["priced_quantity"] == "41" and p["stock_after"] == "38"
    assert p["conversion"]["id"] == conv["id"] and p["conversion"]["version"] == 1

    # a newer recorded version changes the economic result -> fresh preview required
    await owner.post(
        "/api/unit-conversions",
        {"from_unit": "crate", "to_unit": "kg", "factor": "21", "provenance": "re-weighed, 2026-11-29"},
    )
    r = await owner.confirm(d)
    assert r.status_code == 409 and r.json()["error"]["code"] == "preview_changed"
    refreshed = r.json()["error"]["details"]["draft"]
    assert refreshed["preview"]["gross_paise"] == "63000" and refreshed["preview"]["conversion"]["version"] == 2
    out = await confirm_ok(owner, refreshed)
    s = out["receipt"]["result"]["sale"]
    assert s["conversion"]["factor"] == "21" and s["conversion"]["version"] == 2 and s["price_unit"] == "kg"
    assert superuser_sql("SELECT conversion_factor, conversion_version FROM sale")[0][1] == 2
    assert (await owner.get(f"/api/lots/{lot['id']}")).json()["available_quantity"] == "38"

    # the inverse direction is never derived
    kg_lot = await owner.create_lot(farmer["id"], quantity="100", unit="kg", transport_paise="0", labour_flat_paise="0")
    r = await owner.post(
        "/api/sales/drafts",
        {
            "lot_id": kg_lot["id"],
            "buyer_id": buyer["id"],
            "quantity": "10",
            "rate_rupees": "300",
            "price_unit": "crate",
            "payment_mode": "credit",
        },
    )
    assert r.status_code == 422

    staff_phone = "+919811111112"
    inv = (await owner.post("/api/invites", {"phone": staff_phone, "role_preset": "trusted"})).json()
    staff = client_factory()
    await staff.login(staff_phone)
    assert (await staff.post(f"/api/invites/{inv['token']}/accept", ws=False)).status_code == 200
    staff.ws = owner.ws
    r = await staff.post(
        "/api/unit-conversions", {"from_unit": "crate", "to_unit": "kg", "factor": "1", "provenance": "x"}
    )
    assert r.status_code == 403
    assert len((await staff.get("/api/unit-conversions")).json()["items"]) == 2
    all_journals_balanced()


async def test_c10_preview_and_receipt_show_remaining_stock(owner: ApiClient, farmer: dict[str, Any]) -> None:
    buyer = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    lot = await owner.create_lot(farmer["id"])
    d = await draft_ok(owner, "/api/sales/drafts", _body(lot, buyer, quantity="12", rate_rupees="340"))
    assert (d["preview"]["stock_before"], d["preview"]["stock_after"]) == ("40", "28")
    out = await confirm_ok(owner, d)
    assert out["receipt"]["result"]["sale"]["lot_remaining_quantity"] == "28"
    assert "28 crate left on" in out["receipt"]["summary"]
    replay = await confirm_ok(owner, d)
    assert replay["receipt"]["result"]["sale"]["lot_remaining_quantity"] == "28"


def _backdate(event_id: str, day: Any) -> None:
    superuser_sql(
        "UPDATE business_event SET effective_date = %s, posting_date = %s WHERE id = %s", (day, day, event_id)
    )
    superuser_sql(
        "UPDATE journal SET effective_date = %s, posting_date = %s WHERE business_event_id = %s", (day, day, event_id)
    )
    superuser_sql("UPDATE sale SET effective_date = %s WHERE business_event_id = %s", (day, event_id))


async def test_d15_scenario7_prior_period_correction(owner: ApiClient, farmer: dict[str, Any]) -> None:
    b1 = await owner.create_party("Gupta", ["buyer"], locality="Azadpur")
    b2 = await owner.create_party("Verma", ["buyer"], locality="Okhla")
    lot = await owner.create_lot(farmer["id"])
    out = await sale(owner, lot["id"], b1["id"], "12", "340", "credit")
    receipt = out["receipt"]
    yday = today_kolkata() - timedelta(days=1)
    _backdate(receipt["business_event_id"], yday)
    before_today = (await owner.get("/api/reports/day-summary")).json()
    assert before_today["sales"]["full_settlement"]["gross_paise"] == "0"

    r = await owner.post(
        "/api/amendments/drafts",
        {
            "target_kind": "sale",
            "target_id": receipt["id"],
            "replacement": {"buyer_id": b2["id"], "rate_rupees": "330"},
            "reason": "wrong buyer and rate",
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["preview"]["prior_period"] is True
    assert (await owner.confirm(r.json())).status_code == 200

    # both parties adjusted once: debt moves from Gupta to Verma at the corrected rate
    assert (await balances(owner, b1["id"]))["buyer_receivable_paise"] == "0"
    assert (await balances(owner, b2["id"]))["buyer_receivable_paise"] == "396000"
    # 6% of 3,960 = 237.60 -> 238; labour 200 from intake
    assert (await balances(owner, farmer["id"]))["farmer_payable_paise"] == str(396000 - 23800 - 20000)
    assert (await owner.get(f"/api/lots/{lot['id']}")).json()["available_quantity"] == "28"

    today = (await owner.get("/api/reports/day-summary")).json()
    # D-15: not counted in today's volume, labelled as prior-period adjustments
    assert today["sales"]["full_settlement"] == {
        "count": "0",
        "gross_paise": "0",
        "farmer_fee_paise": "0",
        "buyer_fee_paise": "0",
    }
    assert today["commission_accrued_paise"] == "0"
    assert today["prior_period_commission_adjustment_paise"] == str(23800 - 24500)
    assert len(today["prior_period_adjustments"]) >= 2
    assert {a["effective_date"] for a in today["prior_period_adjustments"]} == {yday.isoformat()}

    # the original day now shows only the corrected sale, never both
    yd = (await owner.get("/api/reports/day-summary", params={"date": yday.isoformat()})).json()
    assert yd["sales"]["full_settlement"]["count"] == "1"
    assert yd["sales"]["full_settlement"]["gross_paise"] == "396000"
    assert yd["sales"]["full_settlement"]["farmer_fee_paise"] == "23800"
    assert superuser_sql("SELECT count(*) FROM sale")[0][0] == 2
    all_journals_balanced()
