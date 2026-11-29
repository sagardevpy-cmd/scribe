"""F-02..F-10, POL-01..03 financial fixtures and payment/settlement concurrency (S3-02..S3-09, S3-13, S3-14)."""

from __future__ import annotations

import asyncio
from typing import Any

from tests.conftest import ApiClient, superuser_sql
from tests.money_helpers import all_journals_balanced, balances, confirm_ok, draft_ok, ledger_totals, opening, sale

NO_HANDLING = {"basis": "none"}


def charges(payer: str, farmer: str, buyer: str) -> dict[str, Any]:
    return {
        "commission": {"payer": payer, "farmer_percent": farmer, "buyer_percent": buyer},
        "labour": {"basis": "none"},
        "transport": {"basis": "none"},
    }


async def workspace(c: ApiClient, ch: dict[str, Any], configuration: str = "commission_agent") -> None:
    body = {
        "business_name": "Fixture Traders",
        "mandi_city": "Azadpur, Delhi",
        "shop_ref": None,
        "configuration": configuration,
        "preferred_language": "hi",
        "day_close_reminder_time": "20:00",
        "charges": ch,
    }
    r = await c.post("/api/workspaces", body, ws=False)
    assert r.status_code == 201, r.text
    c.ws = r.json()["id"]


async def people(c: ApiClient) -> tuple[dict, dict, dict]:
    farmer = await c.create_party("Ramesh", ["farmer"], locality="Baldi")
    buyer = await c.create_party("Salim", ["buyer"], locality="Azadpur")
    lot = await c.create_lot(farmer["id"], transport_paise=None, quantity="100")
    return farmer, buyer, lot


async def fresh(client_factory: Any, ch: dict[str, Any], configuration: str = "commission_agent") -> ApiClient:
    c = client_factory()
    await c.login("+919800000001")
    await workspace(c, ch, configuration)
    return c


async def test_f02_pol01_two_sided_fee(client_factory: Any) -> None:
    c = await fresh(client_factory, charges("both", "2", "1"))
    farmer, buyer, lot = await people(c)
    d = await draft_ok(
        c,
        "/api/sales/drafts",
        {
            "lot_id": lot["id"],
            "buyer_id": buyer["id"],
            "quantity": "10",
            "rate_rupees": "100",
            "payment_mode": "credit",
        },
    )
    p = d["preview"]
    assert (p["gross_paise"], p["farmer_fee_paise"], p["buyer_fee_paise"]) == ("100000", "2000", "1000")
    assert p["farmer_payable_after_paise"] == "98000" and p["buyer_due_after_paise"] == "101000"
    await confirm_ok(c, d)
    assert (await balances(c, farmer["id"]))["farmer_payable_paise"] == "98000"
    assert (await balances(c, buyer["id"]))["buyer_receivable_paise"] == "101000"
    assert ledger_totals()["commission_income"] == -3000
    all_journals_balanced()


async def test_f03_fee_only_broker(client_factory: Any) -> None:
    c = await fresh(client_factory, charges("both", "2", "1"), "independent_broker")
    farmer, buyer, lot = await people(c)
    out = await sale(c, lot["id"], buyer["id"], "10", "100", "credit")
    s = out["receipt"]["result"]["sale"]
    assert s["deal_mode"] == "fee_only" and s["gross_paise"] == "100000"
    totals = ledger_totals()
    assert totals == {"fee_receivable": 3000, "commission_income": -3000}
    rows = superuser_sql(
        "SELECT p.short_ref, jl.debit_paise FROM journal_line jl JOIN party p ON p.id = jl.party_id "
        "WHERE jl.account = 'fee_receivable' ORDER BY jl.debit_paise DESC"
    )
    assert rows == [(farmer["short_ref"], 2000), (buyer["short_ref"], 1000)]
    for party in (farmer, buyer):
        b = await balances(c, party["id"])
        assert b["buyer_receivable_paise"] == "0" and b["farmer_payable_paise"] == "0"
    summary = (await c.get("/api/reports/day-summary")).json()
    assert summary["sales"]["fee_only"]["gross_paise"] == "100000"
    assert summary["sales"]["full_settlement"]["gross_paise"] == "0"
    # fee collection from the buyer
    col = await draft_ok(c, "/api/collections/drafts", {"party_id": buyer["id"], "amount_paise": "1000", "mode": "upi"})
    assert col["preview"]["allocations"][0]["account"] == "fee_receivable"
    await confirm_ok(c, col)
    assert ledger_totals()["fee_receivable"] == 2000
    r = await c.post(
        "/api/sales/drafts",
        {
            "lot_id": lot["id"],
            "buyer_id": buyer["id"],
            "quantity": "1",
            "rate_rupees": "1",
            "payment_mode": "cash",
            "amount_received_paise": "100",
        },
    )
    assert r.status_code == 422
    all_journals_balanced()


async def test_f04_advance_recovery_cap(client_factory: Any) -> None:
    c = await fresh(client_factory, charges("none", "0", "0"))
    farmer, buyer, lot = await people(c)
    adv = await draft_ok(
        c, "/api/advances/drafts", {"farmer_id": farmer["id"], "amount_paise": "100000", "mode": "cash"}
    )
    adv_id = (await confirm_ok(c, adv))["receipt"]["result"]["advance"]["advance_id"]
    await sale(c, lot["id"], buyer["id"], "7", "100", "credit")
    d = await draft_ok(c, "/api/settlements/drafts", {"subject": "lot", "lot_id": lot["id"], "advance_ids": [adv_id]})
    p = d["preview"]
    assert p["proceeds_before_recovery_paise"] == "70000"
    assert p["recovery_paise"] == "70000" and p["advance_remaining_paise"] == "30000" and p["net_paise"] == "0"
    await confirm_ok(c, d)
    b = await balances(c, farmer["id"])
    assert b["farmer_payable_paise"] == "0" and b["farmer_advance_paise"] == "30000"
    assert ledger_totals()["cash"] == -100000


async def test_pol03_recovery_and_reissue(client_factory: Any) -> None:
    c = await fresh(client_factory, charges("none", "0", "0"))
    farmer, buyer, lot = await people(c)
    await opening(c, farmer["id"], "farmer_advance", "200000")
    adv_id = superuser_sql("SELECT id::text FROM advance")[0][0]
    await sale(c, lot["id"], buyer["id"], "15", "100", "credit")
    d = await draft_ok(c, "/api/settlements/drafts", {"subject": "lot", "lot_id": lot["id"]})
    assert d["status"] == "blocked" and d["preview"]["missing_fields"] == ["advance_ids"]
    r = await c.patch(f"/api/drafts/{d['id']}", {"expected_revision": 1, "patch": {"advance_ids": [adv_id]}})
    d = r.json()
    assert d["preview"]["recovery_paise"] == "150000" and d["preview"]["advance_remaining_paise"] == "50000"
    await confirm_ok(c, d)
    await confirm_ok(c, d)
    b = await balances(c, farmer["id"])
    assert b["farmer_payable_paise"] == "0" and b["farmer_advance_paise"] == "50000"
    assert superuser_sql("SELECT count(*) FROM advance_recovery")[0][0] == 1


async def test_negative_position_visible(client_factory: Any) -> None:
    ch = charges("farmer", "6", "0")
    ch["labour"] = {"basis": "flat_per_lot", "payer": "farmer"}
    c = await fresh(client_factory, ch)
    farmer = await c.create_party("Ramesh", ["farmer"], locality="Baldi")
    buyer = await c.create_party("Salim", ["buyer"], locality="Azadpur")
    lot = await c.create_lot(farmer["id"], transport_paise=None, labour_flat_paise="50000", quantity="5")
    await sale(c, lot["id"], buyer["id"], "1", "100", "credit")
    d = await draft_ok(c, "/api/settlements/drafts", {"subject": "lot", "lot_id": lot["id"], "advance_ids": []})
    p = d["preview"]
    assert p["proceeds_before_recovery_paise"] == str(10000 - 600 - 50000)
    assert p["net_paise"] == "-40600" and p["recovery_paise"] == "0" and p["journal_lines"] == []
    assert any("no loan" in w for w in p["warnings"])
    await confirm_ok(c, d)


async def test_f05_f07_partial_and_unapplied(client_factory: Any) -> None:
    c = await fresh(client_factory, charges("both", "2", "1"))
    _farmer, buyer, lot = await people(c)
    await sale(c, lot["id"], buyer["id"], "10", "100", "credit")
    d = await draft_ok(c, "/api/collections/drafts", {"party_id": buyer["id"], "amount_paise": "40000", "mode": "cash"})
    assert d["preview"]["buyer_due_after_paise"] == "61000" and d["preview"]["unapplied_paise"] == "0"
    await confirm_ok(c, d)
    assert (await balances(c, buyer["id"]))["buyer_receivable_paise"] == "61000"
    assert superuser_sql("SELECT count(*) FROM sale")[0][0] == 1
    d = await draft_ok(
        c, "/api/collections/drafts", {"party_id": buyer["id"], "amount_paise": "100000", "mode": "bank"}
    )
    assert d["preview"]["unapplied_paise"] == "39000"
    assert any("not income" in w for w in d["preview"]["warnings"])
    assert {
        "account": "party_credit",
        "party_ref": buyer["short_ref"],
        "debit_paise": "0",
        "credit_paise": "39000",
    } in d["preview"]["journal_lines"]
    await confirm_ok(c, d)
    b = await balances(c, buyer["id"])
    assert b["buyer_receivable_paise"] == "0" and b["party_credit_paise"] == "39000"
    assert ledger_totals()["commission_income"] == -3000
    all_journals_balanced()


async def test_f06_s307_payouts_and_advance(client_factory: Any) -> None:
    c = await fresh(client_factory, charges("farmer", "2", "0"))
    farmer, buyer, lot = await people(c)
    await sale(c, lot["id"], buyer["id"], "10", "100", "credit")
    d = await draft_ok(c, "/api/payouts/drafts", {"farmer_id": farmer["id"], "amount_paise": "50000", "mode": "cash"})
    assert d["can_confirm"] and d["preview"]["payable_after_paise"] == "48000"
    await confirm_ok(c, d)
    assert (await balances(c, buyer["id"]))["buyer_receivable_paise"] == "100000"
    d = await draft_ok(c, "/api/payouts/drafts", {"farmer_id": farmer["id"], "amount_paise": "60000", "mode": "upi"})
    assert d["status"] == "blocked" and d["preview"]["missing_fields"] == ["excess_as_advance"]
    assert (await c.confirm(d)).status_code == 409
    r = await c.patch(f"/api/drafts/{d['id']}", {"expected_revision": 1, "patch": {"excess_as_advance": True}})
    d = r.json()
    assert d["preview"]["from_payable_paise"] == "48000" and d["preview"]["new_advance_paise"] == "12000"
    await confirm_ok(c, d)
    b = await balances(c, farmer["id"])
    assert b["farmer_payable_paise"] == "0" and b["farmer_advance_paise"] == "12000"
    assert superuser_sql("SELECT source, amount_paise, money_account FROM advance") == [("payout_excess", 12000, "upi")]
    assert (await balances(c, buyer["id"]))["buyer_receivable_paise"] == "100000"
    assert ledger_totals()["cash"] == -50000 and ledger_totals()["upi"] == -60000
    all_journals_balanced()


async def test_f08_cumulative_rounding(owner: ApiClient, farmer: dict[str, Any]) -> None:
    buyer = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    lot = await owner.create_lot(farmer["id"])
    fees = []
    for _ in range(3):
        out = await sale(owner, lot["id"], buyer["id"], "1", "25", "credit")
        fees.append(int(out["receipt"]["result"]["sale"]["farmer_fee_paise"]))
    # 6% of 75 = 4.50 -> 5; independently rounded 1.50 x 3 would give 6
    assert fees == [200, 100, 200] and sum(fees) == 500
    assert ledger_totals()["commission_income"] == -500


async def test_f10_return_is_stock_only(owner: ApiClient, farmer: dict[str, Any]) -> None:
    lot = await owner.create_lot(farmer["id"])
    before = ledger_totals()
    d = await draft_ok(
        owner, f"/api/lots/{lot['id']}/returns/drafts", {"quantity": "5", "reason": "unsold, taken back"}
    )
    assert d["preview"]["stock_after"] == "35" and d["preview"]["journal_lines"] == []
    await confirm_ok(owner, d)
    assert (await owner.get(f"/api/lots/{lot['id']}")).json()["available_quantity"] == "35"
    assert ledger_totals() == before
    assert superuser_sql("SELECT movement_type, quantity FROM quantity_movement WHERE movement_type = 'returned'") == [
        ("returned", 5)
    ]
    assert superuser_sql("SELECT count(*) FROM sale")[0][0] == 0
    assert superuser_sql("SELECT count(*) FROM payment")[0][0] == 0
    r = await owner.post(f"/api/lots/{lot['id']}/returns/drafts", {"quantity": "36", "reason": "x"})
    assert r.status_code == 422


async def _two_debts(c: ApiClient) -> tuple[dict, list[dict]]:
    buyer = await c.create_party("Salim", ["buyer"], locality="Azadpur")
    await opening(c, buyer["id"], "buyer_receivable", "300000")
    farmer = await c.create_party("Ramesh", ["farmer"], locality="Baldi")
    lot = await c.create_lot(farmer["id"], transport_paise=None)
    await sale(c, lot["id"], buyer["id"], "20", "100", "credit")
    debts = (await c.get(f"/api/parties/{buyer['id']}/ledger")).json()["debts"]
    return buyer, debts


async def test_pol02_fifo_and_override(client_factory: Any) -> None:
    c = await fresh(client_factory, charges("none", "0", "0"))
    buyer, debts = await _two_debts(c)
    assert [d["outstanding_paise"] for d in debts] == ["300000", "200000"]
    d = await draft_ok(
        c, "/api/collections/drafts", {"party_id": buyer["id"], "amount_paise": "100000", "mode": "cash"}
    )
    assert d["preview"]["allocation_mode"] == "oldest_first"
    assert [(a["debt_id"], a["outstanding_after_paise"]) for a in d["preview"]["allocations"]] == [
        (debts[0]["debt_id"], "200000")
    ]
    await confirm_ok(c, d)
    after = (await c.get(f"/api/parties/{buyer['id']}/ledger")).json()["debts"]
    assert [x["outstanding_paise"] for x in after] == ["200000", "200000"]
    # explicit override targets the newer debt and is preserved through confirm
    d = await draft_ok(
        c,
        "/api/collections/drafts",
        {
            "party_id": buyer["id"],
            "amount_paise": "50000",
            "mode": "upi",
            "allocations": [{"debt_id": debts[1]["debt_id"], "amount_paise": "50000"}],
        },
    )
    assert d["preview"]["allocation_mode"] == "explicit"
    await confirm_ok(c, d)
    after = (await c.get(f"/api/parties/{buyer['id']}/ledger")).json()
    assert [x["outstanding_paise"] for x in after["debts"]] == ["200000", "150000"]
    assert [a["debt_id"] for a in after["allocations"]] == [debts[0]["debt_id"], debts[1]["debt_id"]]
    r = await c.post(
        "/api/collections/drafts",
        {
            "party_id": buyer["id"],
            "amount_paise": "50000",
            "mode": "upi",
            "allocations": [{"debt_id": debts[1]["debt_id"], "amount_paise": "150001"}],
        },
    )
    assert r.status_code == 422  # allocations exceed the amount received: invalid input, not a balance change
    over = await draft_ok(
        c,
        "/api/collections/drafts",
        {
            "party_id": buyer["id"],
            "amount_paise": "150001",
            "mode": "upi",
            "allocations": [{"debt_id": debts[1]["debt_id"], "amount_paise": "150001"}],
        },
    )
    assert over["status"] == "blocked" and over["preview"]["missing_fields"] == ["allocations"]
    assert "only ₹1,500.00 is outstanding" in over["preview"]["warnings"][0]


async def test_competing_collections_same_debt(client_factory: Any) -> None:
    c = await fresh(client_factory, charges("none", "0", "0"))
    buyer, _debts = await _two_debts(c)
    body = {"party_id": buyer["id"], "amount_paise": "500000", "mode": "cash"}
    d1 = await draft_ok(c, "/api/collections/drafts", body)
    d2 = await draft_ok(c, "/api/collections/drafts", body)
    r1, r2 = await asyncio.gather(c.confirm(d1), c.confirm(d2))
    statuses = sorted([r1.status_code, r2.status_code])
    assert statuses == [200, 409], (r1.text, r2.text)
    loser = r1 if r1.status_code == 409 else r2
    assert loser.json()["error"]["code"] == "preview_changed"
    refreshed = loser.json()["error"]["details"]["draft"]
    assert refreshed["preview"]["allocations"] == [] and refreshed["preview"]["unapplied_paise"] == "500000"
    assert superuser_sql("SELECT sum(amount_paise) FROM allocation")[0][0] == 500000
    assert (await balances(c, buyer["id"]))["buyer_receivable_paise"] == "0"
    # explicit allocations competing for the same debt: the second no longer fits
    farmer = await c.create_party("Mohan", ["farmer"], locality="Narela")
    lot = await c.create_lot(farmer["id"], transport_paise=None)
    await sale(c, lot["id"], buyer["id"], "10", "100", "credit")
    debt = [
        x for x in (await c.get(f"/api/parties/{buyer['id']}/ledger")).json()["debts"] if x["outstanding_paise"] != "0"
    ]
    body = {
        "party_id": buyer["id"],
        "amount_paise": "100000",
        "mode": "cash",
        "allocations": [{"debt_id": debt[0]["debt_id"], "amount_paise": "100000"}],
    }
    e1 = await draft_ok(c, "/api/collections/drafts", body)
    e2 = await draft_ok(c, "/api/collections/drafts", body)
    r1, r2 = await asyncio.gather(c.confirm(e1), c.confirm(e2))
    assert sorted([r1.status_code, r2.status_code]) == [200, 409]
    loser = r1 if r1.status_code == 409 else r2
    assert loser.json()["error"]["code"] == "preview_changed"
    refreshed = loser.json()["error"]["details"]["draft"]
    assert refreshed["status"] == "blocked" and refreshed["preview"]["missing_fields"] == ["allocations"]
    assert refreshed["revision"] == 2 and not refreshed["can_confirm"]
    assert superuser_sql(
        "SELECT sum(amount_paise) FROM allocation WHERE receivable_id = %s", (debt[0]["debt_id"],)
    ) == [(100000,)]
    all_journals_balanced()


async def test_competing_settlement_and_payout(client_factory: Any) -> None:
    c = await fresh(client_factory, charges("none", "0", "0"))
    farmer, buyer, lot = await people(c)
    await opening(c, farmer["id"], "farmer_advance", "100000")
    adv_id = superuser_sql("SELECT id::text FROM advance")[0][0]
    await sale(c, lot["id"], buyer["id"], "10", "100", "credit")
    s = await draft_ok(c, "/api/settlements/drafts", {"subject": "lot", "lot_id": lot["id"], "advance_ids": [adv_id]})
    p = await draft_ok(c, "/api/payouts/drafts", {"farmer_id": farmer["id"], "amount_paise": "80000", "mode": "cash"})
    r1, r2 = await asyncio.gather(c.confirm(s), c.confirm(p))
    assert sorted([r1.status_code, r2.status_code]) == [200, 409]
    b = await balances(c, farmer["id"])
    assert int(b["farmer_payable_paise"]) >= 0
    assert int(b["farmer_advance_paise"]) >= 0
    all_journals_balanced()


async def test_cost_payment(owner: ApiClient, farmer: dict[str, Any]) -> None:
    await owner.create_lot(farmer["id"])
    d = await draft_ok(
        owner, "/api/cost-payments/drafts", {"category": "labour", "amount_paise": "15000", "mode": "cash"}
    )
    assert d["preview"]["owed_after_paise"] == "5000"
    await confirm_ok(owner, d)
    assert ledger_totals()["labour_payable"] == -5000
    r = await owner.post("/api/cost-payments/drafts", {"category": "labour", "amount_paise": "5001", "mode": "cash"})
    assert r.status_code == 422
    summary = (await owner.get("/api/reports/day-summary")).json()
    assert summary["cost_payments_by_mode"]["cash"] == "15000"
    assert summary["closing"]["labour_payable_paise"] == "5000"


async def test_capabilities(owner: ApiClient, farmer: dict[str, Any], client_factory: Any) -> None:
    lot = await owner.create_lot(farmer["id"])
    r = await owner.post("/api/invites", {"phone": "+919811111111", "role_preset": "sales"})
    token = r.json()["token"]
    staff = client_factory()
    await staff.login("+919811111111")
    assert (await staff.post(f"/api/invites/{token}/accept", ws=False)).status_code == 200
    staff.ws = owner.ws
    buyer = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    r = await staff.post(
        "/api/sales/drafts",
        {"lot_id": lot["id"], "buyer_id": buyer["id"], "quantity": "1", "rate_rupees": "10", "payment_mode": "credit"},
    )
    assert r.status_code == 201
    r = await staff.post("/api/collections/drafts", {"party_id": buyer["id"], "amount_paise": "100", "mode": "cash"})
    assert r.status_code == 403
    r = await staff.post("/api/settlements/drafts", {"subject": "lot", "lot_id": lot["id"], "advance_ids": []})
    assert r.status_code == 403
    assert (await staff.get("/api/reports/day-summary")).status_code == 403


async def test_s314_party_credit_applied_at_most_once(client_factory: Any) -> None:
    c = await fresh(client_factory, charges("none", "0", "0"))
    _farmer, buyer, lot = await people(c)
    d = await draft_ok(c, "/api/collections/drafts", {"party_id": buyer["id"], "amount_paise": "50000", "mode": "cash"})
    assert d["preview"]["unapplied_paise"] == "50000" and d["preview"]["allocations"] == []
    await confirm_ok(c, d)
    assert (await balances(c, buyer["id"]))["party_credit_paise"] == "50000"
    await sale(c, lot["id"], buyer["id"], "3", "100", "credit")
    body = {"party_id": buyer["id"], "amount_paise": "30000", "mode": "party_credit"}
    a1 = await draft_ok(c, "/api/collections/drafts", body)
    a2 = await draft_ok(c, "/api/collections/drafts", body)
    assert a1["preview"]["journal_lines"] == [
        {"account": "party_credit", "party_ref": buyer["short_ref"], "debit_paise": "30000", "credit_paise": "0"},
        {"account": "buyer_receivable", "party_ref": buyer["short_ref"], "debit_paise": "0", "credit_paise": "30000"},
    ]
    assert a1["preview"]["party_credit_after_paise"] == "20000"
    await confirm_ok(c, a1)
    r = await c.confirm(a2)
    assert r.status_code == 409 and r.json()["error"]["code"] == "preview_changed"
    refreshed = r.json()["error"]["details"]["draft"]
    assert refreshed["status"] == "blocked" and refreshed["preview"]["missing_fields"] == ["amount_paise"]
    b = await balances(c, buyer["id"])
    assert b["party_credit_paise"] == "20000" and b["buyer_receivable_paise"] == "0"
    over = await draft_ok(c, "/api/collections/drafts", {**body, "amount_paise": "20001"})
    assert over["status"] == "blocked" and "Only ₹200.00 of credit" in over["preview"]["warnings"][0]
    totals = ledger_totals()
    assert totals["cash"] == 50000 and "commission_income" not in totals
    summary = (await c.get("/api/reports/day-summary")).json()
    assert summary["collections_by_mode"]["cash"] == "50000"
    assert summary["party_credit_applied_paise"] == "30000"
    all_journals_balanced()


async def test_farmer_day_settlement_and_later_sales(owner: ApiClient, farmer: dict[str, Any]) -> None:
    buyer = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    lot1 = await owner.create_lot(farmer["id"])
    lot2 = await owner.create_lot(farmer["id"], quantity="10")
    await sale(owner, lot1["id"], buyer["id"], "10", "100", "credit")
    await sale(owner, lot2["id"], buyer["id"], "10", "50", "credit")
    d = await draft_ok(owner, "/api/settlements/drafts", {"subject": "farmer_day", "farmer_id": farmer["id"]})
    p = d["preview"]
    assert d["can_confirm"] and p["lots"] == sorted([lot1["short_ref"], lot2["short_ref"]])
    # 6% of 1,000 = 60 and 6% of 500 = 30 (per lot); labour 5/crate on 40 + 10 crates
    assert (p["gross_paise"], p["farmer_fee_paise"], p["labour_paise"]) == ("150000", "9000", "25000")
    assert p["net_paise"] == str(150000 - 9000 - 25000)
    await confirm_ok(owner, d)
    # lot1 still has stock: a later sale is settled separately, the first settlement's items are not reused
    await sale(owner, lot1["id"], buyer["id"], "5", "100", "credit")
    d2 = await draft_ok(owner, "/api/settlements/drafts", {"subject": "lot", "lot_id": lot1["id"], "advance_ids": []})
    p2 = d2["preview"]
    assert (p2["gross_paise"], p2["farmer_fee_paise"], p2["labour_paise"]) == ("50000", "3000", "0")
    await confirm_ok(owner, d2)
    assert superuser_sql("SELECT count(*), count(DISTINCT sale_id) FROM settlement_item WHERE item_type = 'sale'") == [
        (3, 3)
    ]


async def test_repeat_opening_balance_is_visible(owner: ApiClient) -> None:
    buyer = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    await opening(owner, buyer["id"], "buyer_receivable", "650000")
    body = {
        "party_id": buyer["id"],
        "kind": "buyer_receivable",
        "amount_paise": "650000",
        "effective_date": "2026-11-01",
        "source_note": "old khata book",
    }
    d = await draft_ok(owner, "/api/opening-balances/drafts", body)
    p = d["preview"]
    assert [e["amount_paise"] for e in p["existing_openings"]] == ["650000"]
    assert p["warnings"] == [
        "An opening balance of ₹6,500.00 for this party is already recorded on 2026-11-01 (old khata book). "
        "Confirm only if this is an additional amount."
    ]
    assert d["can_confirm"]
    other = await draft_ok(
        owner, "/api/opening-balances/drafts", {**body, "kind": "buyer_receivable", "amount_paise": "1"}
    )
    assert other["preview"]["existing_openings"] and other["preview"]["warnings"]
    farmer = await owner.create_party("Ramesh", ["farmer"], locality="Baldi")
    fresh_d = await draft_ok(
        owner, "/api/opening-balances/drafts", {**body, "party_id": farmer["id"], "kind": "farmer_advance"}
    )
    assert fresh_d["preview"]["existing_openings"] == [] and fresh_d["preview"]["warnings"] == []
    # a deliberate second entry still posts, and the earlier one is unchanged
    await confirm_ok(owner, d)
    assert (await balances(owner, buyer["id"]))["buyer_receivable_paise"] == "1300000"
