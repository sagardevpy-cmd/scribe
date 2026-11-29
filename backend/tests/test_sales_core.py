"""Sale draft kind: preview, posting matrix, cash atomic collection, stock rules, replay, oversell race."""

from __future__ import annotations

import asyncio
from typing import Any

from tests.conftest import ApiClient, superuser_sql
from tests.money_helpers import all_journals_balanced, balances, confirm_ok, draft_ok, sale


async def _setup(owner: ApiClient, farmer: dict[str, Any]) -> tuple[dict, dict]:
    lot = await owner.create_lot(farmer["id"])
    buyer = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    return lot, buyer


async def test_credit_sale_preview_and_posting(owner: ApiClient, farmer: dict[str, Any]) -> None:
    lot, buyer = await _setup(owner, farmer)
    d = await draft_ok(
        owner,
        "/api/sales/drafts",
        {
            "lot_id": lot["id"],
            "buyer_id": buyer["id"],
            "quantity": "12",
            "rate_rupees": "340",
            "payment_mode": "credit",
        },
    )
    p = d["preview"]
    assert d["kind"] == "sale" and d["can_confirm"]
    assert p["gross_paise"] == "408000" and p["farmer_fee_paise"] == "24500" and p["buyer_fee_paise"] == "0"
    assert p["stock_before"] == "40" and p["stock_after"] == "28"
    assert p["buyer_due_before_paise"] == "0" and p["buyer_due_after_paise"] == "408000"
    assert p["farmer_payable_before_paise"] == "-20000" and p["farmer_payable_after_paise"] == str(
        -20000 + 408000 - 24500
    )
    assert p["journal_lines"] == [
        {"account": "buyer_receivable", "party_ref": buyer["short_ref"], "debit_paise": "408000", "credit_paise": "0"},
        {"account": "farmer_payable", "party_ref": "F-101", "debit_paise": "0", "credit_paise": "408000"},
        {"account": "farmer_payable", "party_ref": "F-101", "debit_paise": "24500", "credit_paise": "0"},
        {"account": "commission_income", "party_ref": None, "debit_paise": "0", "credit_paise": "24500"},
    ]
    assert superuser_sql("SELECT count(*) FROM sale")[0][0] == 0
    out = await confirm_ok(owner, d, "sale-key-0001")
    assert out["receipt"]["kind"] == "sale"
    s = out["receipt"]["result"]["sale"]
    assert s["gross_paise"] == "408000" and s["quantity"] == "12" and s["rate_rupees"] == "340.00"
    again = await confirm_ok(owner, d, "sale-key-0001")
    assert again["receipt"]["id"] == out["receipt"]["id"]
    other_key = await confirm_ok(owner, d, "sale-key-0002")
    assert other_key["receipt"]["id"] == out["receipt"]["id"]
    assert superuser_sql("SELECT count(*) FROM sale")[0][0] == 1
    assert (await balances(owner, buyer["id"]))["buyer_receivable_paise"] == "408000"
    assert (await owner.get(f"/api/lots/{lot['id']}")).json()["available_quantity"] == "28"
    all_journals_balanced()


async def test_cash_sale_collects_atomically(owner: ApiClient, farmer: dict[str, Any]) -> None:
    lot, buyer = await _setup(owner, farmer)
    out = await sale(owner, lot["id"], buyer["id"], "18", "330", "cash")
    assert out["receipt"]["result"]["sale"]["amount_received_paise"] == "594000"
    assert (await balances(owner, buyer["id"]))["buyer_receivable_paise"] == "0"
    assert superuser_sql("SELECT kind, money_account, amount_paise FROM payment") == [("collection", "cash", 594000)]
    assert superuser_sql("SELECT sum(amount_paise) FROM allocation")[0][0] == 594000
    cash = superuser_sql("SELECT sum(debit_paise) - sum(credit_paise) FROM journal_line WHERE account = 'cash'")
    assert cash[0][0] == 594000
    # a later collection finds nothing outstanding for this sale
    ledger = (await owner.get(f"/api/parties/{buyer['id']}/ledger")).json()
    assert all(d["outstanding_paise"] == "0" for d in ledger["debts"])


async def test_partial_cash_received(owner: ApiClient, farmer: dict[str, Any]) -> None:
    lot, buyer = await _setup(owner, farmer)
    await sale(owner, lot["id"], buyer["id"], "10", "100", "upi", amount_received_paise="40000")
    assert (await balances(owner, buyer["id"]))["buyer_receivable_paise"] == "60000"
    r = await owner.post(
        "/api/sales/drafts",
        {
            "lot_id": lot["id"],
            "buyer_id": buyer["id"],
            "quantity": "1",
            "rate_rupees": "100",
            "payment_mode": "cash",
            "amount_received_paise": "10001",
        },
    )
    assert r.status_code == 422 and "amount_received_paise" in r.json()["error"]["details"]["fields"]


async def test_credit_to_cash_patch(owner: ApiClient, farmer: dict[str, Any]) -> None:
    """F-09: change credit to cash before confirming; receivable reduced once."""
    lot, buyer = await _setup(owner, farmer)
    d = await draft_ok(
        owner,
        "/api/sales/drafts",
        {
            "lot_id": lot["id"],
            "buyer_id": buyer["id"],
            "quantity": "10",
            "rate_rupees": "320",
            "payment_mode": "credit",
        },
    )
    r = await owner.patch(f"/api/drafts/{d['id']}", {"expected_revision": 1, "patch": {"payment_mode": "cash"}})
    assert r.status_code == 200, r.text
    d2 = r.json()
    assert d2["revision"] == 2 and d2["preview"]["amount_received_paise"] == "320000"
    assert d2["preview"]["buyer_due_after_paise"] == "0"
    stale = await owner.confirm(d)
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "stale_revision"
    await confirm_ok(owner, d2)
    await confirm_ok(owner, d2)
    assert (await balances(owner, buyer["id"]))["buyer_receivable_paise"] == "0"
    assert superuser_sql("SELECT count(*), sum(amount_paise) FROM payment") == [(1, 320000)]


async def test_validation_rules(owner: ApiClient, farmer: dict[str, Any]) -> None:
    lot, buyer = await _setup(owner, farmer)
    base = {
        "lot_id": lot["id"],
        "buyer_id": buyer["id"],
        "quantity": "1",
        "rate_rupees": "10",
        "payment_mode": "credit",
    }
    r = await owner.post("/api/sales/drafts", {**base, "quantity": "1.5"})
    assert r.status_code == 422 and "quantity" in r.json()["error"]["details"]["fields"]
    r = await owner.post("/api/sales/drafts", {**base, "price_unit": "kg"})
    assert r.status_code == 422 and "price_unit" in r.json()["error"]["details"]["fields"]
    r = await owner.post("/api/sales/drafts", {**base, "buyer_id": farmer["id"]})
    assert r.status_code == 422 and "buyer_id" in r.json()["error"]["details"]["fields"]
    r = await owner.post("/api/sales/drafts", {**base, "quantity": "41"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "insufficient_stock"
    r = await owner.post("/api/sales/drafts", {**base, "rate_rupees": 10})
    assert r.status_code == 422
    r = await owner.post("/api/sales/drafts", {**base, "gross_paise": "1"})
    assert r.status_code == 422 and "gross_paise" in r.json()["error"]["details"]["fields"]


async def test_missing_rate_blocks_then_patch(owner: ApiClient, farmer: dict[str, Any]) -> None:
    lot, buyer = await _setup(owner, farmer)
    d = await draft_ok(
        owner,
        "/api/sales/drafts",
        {"lot_id": lot["id"], "buyer_id": buyer["id"], "quantity": "12", "payment_mode": "credit"},
    )
    assert d["status"] == "blocked" and d["preview"]["missing_fields"] == ["rate_rupees"] and not d["can_confirm"]
    r = await owner.patch(f"/api/drafts/{d['id']}", {"expected_revision": 1, "patch": {"rate_rupees": "340"}})
    assert r.status_code == 200 and r.json()["can_confirm"] and r.json()["preview"]["gross_paise"] == "408000"


async def test_confirm_rechecks_stock(owner: ApiClient, farmer: dict[str, Any]) -> None:
    lot, buyer = await _setup(owner, farmer)
    body = {
        "lot_id": lot["id"],
        "buyer_id": buyer["id"],
        "quantity": "30",
        "rate_rupees": "10",
        "payment_mode": "credit",
    }
    d1 = await draft_ok(owner, "/api/sales/drafts", body)
    d2 = await draft_ok(owner, "/api/sales/drafts", body)
    await confirm_ok(owner, d1)
    r = await owner.confirm(d2)
    assert r.status_code == 409 and r.json()["error"]["code"] == "insufficient_stock"
    assert (await owner.get(f"/api/drafts/{d2['id']}")).json()["status"] == "awaiting_confirmation"


async def test_concurrent_sales_never_oversell(owner: ApiClient, farmer: dict[str, Any]) -> None:
    lot, buyer = await _setup(owner, farmer)
    body = {
        "lot_id": lot["id"],
        "buyer_id": buyer["id"],
        "quantity": "15",
        "rate_rupees": "10",
        "payment_mode": "credit",
    }
    drafts = [await draft_ok(owner, "/api/sales/drafts", body) for _ in range(4)]

    async def drive(d: dict[str, Any]) -> str:
        for _ in range(6):
            r = await owner.confirm(d)
            if r.status_code == 200:
                return "saved"
            code = r.json()["error"]["code"]
            if code == "preview_changed":
                d = r.json()["error"]["details"]["draft"]
                continue
            assert code == "insufficient_stock", r.text
            return code
        raise AssertionError("did not settle")

    outcomes = await asyncio.gather(*(drive(d) for d in drafts))
    assert sorted(outcomes) == ["insufficient_stock", "insufficient_stock", "saved", "saved"]
    sold = superuser_sql("SELECT coalesce(sum(quantity), 0) FROM quantity_movement WHERE movement_type = 'sold'")
    assert sold[0][0] == 30
    assert (await owner.get(f"/api/lots/{lot['id']}")).json()["available_quantity"] == "10"
    fees = superuser_sql("SELECT sum(farmer_fee_paise), max(cumulative_gross_paise) FROM sale")
    assert fees == [(1800, 30000)]
    all_journals_balanced()
