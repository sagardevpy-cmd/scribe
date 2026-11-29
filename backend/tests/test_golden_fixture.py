"""F-01 / S3-01 golden fixture end to end through the API, every number asserted independently."""

from __future__ import annotations

from typing import Any

from tests.conftest import ApiClient, superuser_sql
from tests.money_helpers import all_journals_balanced, balances, confirm_ok, draft_ok, ledger_totals, opening, sale


def _counts() -> dict[str, int]:
    tables = ("business_event", "journal", "journal_line", "payment", "allocation", "advance_recovery", "settlement")
    return {t: superuser_sql(f"SELECT count(*) FROM {t}")[0][0] for t in tables}


async def test_golden_fixture(owner: ApiClient) -> None:
    for name in ("Mohan", "Suresh", "Kishan"):
        await owner.create_party(name, ["farmer"], locality="Narela")
    ramesh = await owner.create_party("Ramesh", ["farmer"], locality="Baldi")
    assert ramesh["short_ref"] == "F-104"
    salim = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    pappu = await owner.create_party("Pappu", ["buyer"], locality="Azadpur")
    gupta = await owner.create_party("Gupta", ["buyer"], locality="Azadpur")

    await opening(owner, ramesh["id"], "farmer_advance", "200000")
    await opening(owner, salim["id"], "buyer_receivable", "650000")
    assert (await balances(owner, salim["id"]))["buyer_receivable_paise"] == "650000"

    # 1. arrival: 40 crates, labour 5/crate farmer-borne, transport 0, advance source explicit (existing opening)
    lot = await owner.create_lot(ramesh["id"], advance_context={"kind": "existing"}, transport_paise="0")
    assert lot["available_quantity"] == "40"
    labour = superuser_sql("SELECT category, payer, amount_paise FROM lot_charge ORDER BY category")
    assert labour == [("labour", "farmer", 20000), ("transport", "farmer", 0)]

    # 2. Salim 12 x 340 credit
    s1 = await sale(owner, lot["id"], salim["id"], "12", "340", "credit")
    assert s1["receipt"]["result"]["sale"]["gross_paise"] == "408000"
    assert (await owner.get(f"/api/lots/{lot['id']}")).json()["available_quantity"] == "28"
    assert (await balances(owner, salim["id"]))["buyer_receivable_paise"] == "1058000"

    # 3. Pappu 18 x 330 cash: one matching collection
    s2 = await sale(owner, lot["id"], pappu["id"], "18", "330", "cash")
    assert s2["receipt"]["result"]["sale"]["gross_paise"] == "594000"
    assert (await owner.get(f"/api/lots/{lot['id']}")).json()["available_quantity"] == "10"
    assert superuser_sql("SELECT kind, money_account, amount_paise FROM payment") == [("collection", "cash", 594000)]
    assert (await balances(owner, pappu["id"]))["buyer_receivable_paise"] == "0"

    # 4. Gupta 10 x 320 credit
    s3 = await sale(owner, lot["id"], gupta["id"], "10", "320", "credit")
    assert s3["receipt"]["result"]["sale"]["gross_paise"] == "320000"
    assert (await owner.get(f"/api/lots/{lot['id']}")).json()["available_quantity"] == "0"
    fees = [int(s["receipt"]["result"]["sale"]["farmer_fee_paise"]) for s in (s1, s2, s3)]
    assert fees == [24500, 35600, 19200] and sum(fees) == 79300

    # 5. settlement: gross 13,220; fee 793; labour 200; recovery 2,000; net 10,227
    adv = superuser_sql("SELECT id::text FROM advance WHERE source = 'opening'")[0][0]
    d = await draft_ok(owner, "/api/settlements/drafts", {"subject": "lot", "lot_id": lot["id"], "advance_ids": [adv]})
    p = d["preview"]
    assert d["can_confirm"], d
    assert p["gross_paise"] == "1322000"
    assert p["farmer_fee_paise"] == "79300"
    assert p["labour_paise"] == "20000"
    assert p["transport_paise"] == "0"
    assert p["proceeds_before_recovery_paise"] == "1222700"
    assert p["recovery_paise"] == "200000"
    assert p["net_paise"] == "1022700"
    assert p["advance_remaining_paise"] == "0"
    out = await confirm_ok(owner, d, "golden-settle-1")
    st = out["receipt"]["result"]["settlement"]
    assert (st["gross_paise"], st["farmer_fee_paise"], st["labour_paise"], st["recovery_paise"], st["net_paise"]) == (
        "1322000",
        "79300",
        "20000",
        "200000",
        "1022700",
    )
    rb = await balances(owner, ramesh["id"])
    assert rb["farmer_payable_paise"] == "1022700" and rb["farmer_advance_paise"] == "0"

    # 6. reading statements/reports creates no economic event
    before = _counts()
    for url in (
        f"/api/parties/{ramesh['id']}/ledger",
        f"/api/parties/{salim['id']}/ledger",
        "/api/reports/day-summary",
    ):
        assert (await owner.get(url)).status_code == 200
    assert _counts() == before

    # 7. Salim pays 5,000 -> due 5,580; Ramesh gross unchanged
    c = await draft_ok(
        owner, "/api/collections/drafts", {"party_id": salim["id"], "amount_paise": "500000", "mode": "cash"}
    )
    assert c["preview"]["buyer_due_after_paise"] == "558000"
    assert [a["amount_paise"] for a in c["preview"]["allocations"]] == ["500000"]
    assert c["preview"]["allocations"][0]["debt_type"] == "opening"
    await confirm_ok(owner, c, "golden-collect-1")
    assert (await balances(owner, salim["id"]))["buyer_receivable_paise"] == "558000"
    assert superuser_sql("SELECT sum(gross_paise) FROM sale WHERE lot_id = %s", (lot["id"],))[0][0] == 1322000

    # 8. replay confirmation / re-request statements: same balances, no duplicate recovery
    before = _counts()
    again = await confirm_ok(owner, d, "golden-settle-1")
    assert again["receipt"]["id"] == out["receipt"]["id"]
    again_c = await confirm_ok(owner, c, "golden-collect-1")
    assert again_c["receipt"]["result"]["collection"]["amount_paise"] == "500000"
    second = await owner.post("/api/settlements/drafts", {"subject": "lot", "lot_id": lot["id"], "advance_ids": [adv]})
    assert second.status_code == 422
    assert _counts() == before
    assert superuser_sql("SELECT count(*), sum(amount_paise) FROM advance_recovery") == [(1, 200000)]
    assert (await balances(owner, salim["id"]))["buyer_receivable_paise"] == "558000"
    assert (await balances(owner, ramesh["id"]))["farmer_payable_paise"] == "1022700"

    totals = ledger_totals()
    assert totals["commission_income"] == -79300
    assert totals["labour_payable"] == -20000
    assert totals["cash"] == 594000 + 500000
    assert totals["opening_balance_control"] == -(200000 + 650000)
    all_journals_balanced()

    summary = (await owner.get("/api/reports/day-summary")).json()
    assert summary["sales"]["full_settlement"]["gross_paise"] == "1322000"
    assert summary["sales"]["full_settlement"]["count"] == "3"
    assert summary["commission_accrued_paise"] == "79300"
    assert summary["collections_by_mode"]["cash"] == "1094000"
    assert summary["closing"]["buyer_dues_paise"] == str(558000 + 320000)
    assert summary["closing"]["farmer_payable_paise"] == "1022700"
    assert summary["closing"]["farmer_advances_paise"] == "0"
    assert summary["open_lots"] == []


async def test_golden_ledger_running_balance(owner: ApiClient, farmer: dict[str, Any]) -> None:
    salim = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    await opening(owner, salim["id"], "buyer_receivable", "650000")
    lot = await owner.create_lot(farmer["id"])
    await sale(owner, lot["id"], salim["id"], "12", "340", "credit")
    led = (await owner.get(f"/api/parties/{salim['id']}/ledger")).json()
    assert [e["running_balance_paise"] for e in led["entries"]] == ["650000", "1058000"]
    assert [d["outstanding_paise"] for d in led["debts"]] == ["650000", "408000"]
    assert led["balances"] == {"buyer_receivable": "1058000"}
