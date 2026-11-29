"""Buyer-paid lot charges charged at sale (cumulative share), day-close charge checks and lot-close checks."""

from __future__ import annotations

import uuid
from typing import Any
from uuid import UUID

from app.context import workspace_transaction
from app.domain.accounting import charge_issues, lot_close_problems
from app.domain.values import today_kolkata
from app.identity import Actor
from tests.conftest import ApiClient
from tests.money_helpers import all_journals_balanced, balances, confirm_ok, draft_ok, ledger_totals, sale
from tests.test_accounting_fixtures import fresh

BUYER_CHARGES = {
    "commission": {"payer": "farmer", "farmer_percent": "6", "buyer_percent": "0"},
    "labour": {"basis": "per_unit", "payer": "buyer", "rate_rupees": "5.00", "unit": "crate"},
    "transport": {"basis": "per_lot_confirmed", "payer": "buyer"},
}


async def _checks(app: Any, c: ApiClient, lot_id: str) -> tuple[list[dict], list[str]]:
    me = (await c.get("/api/auth/me")).json()["user"]
    actor = Actor(UUID(me["id"]), uuid.uuid4(), False, None, None, None)
    async with workspace_transaction(app.state.engine, actor, UUID(c.ws)) as (conn, ctx):
        day = await charge_issues(conn, ctx.workspace_id, today_kolkata())
        lot = await lot_close_problems(conn, ctx, {"id": UUID(lot_id)})
    return day, lot


async def test_buyer_paid_charges_shared_across_sales(app: Any, client_factory: Any) -> None:
    c = await fresh(client_factory, BUYER_CHARGES)
    farmer = await c.create_party("Ramesh", ["farmer"], locality="Baldi")
    salim = await c.create_party("Salim", ["buyer"], locality="Azadpur")
    pappu = await c.create_party("Pappu", ["buyer"], locality="Azadpur")
    lot = await c.create_lot(farmer["id"], transport_paise="30000")
    assert ledger_totals() == {}
    d = await draft_ok(
        c,
        "/api/sales/drafts",
        {
            "lot_id": lot["id"],
            "buyer_id": salim["id"],
            "quantity": "12",
            "rate_rupees": "340",
            "payment_mode": "credit",
        },
    )
    p = d["preview"]
    assert (p["buyer_labour_paise"], p["buyer_transport_paise"]) == ("6000", "9000")
    assert p["buyer_total_paise"] == str(408000 + 6000 + 9000) and p["buyer_due_after_paise"] == "423000"
    assert {"account": "labour_payable", "party_ref": None, "debit_paise": "0", "credit_paise": "6000"} in p[
        "journal_lines"
    ]
    await confirm_ok(c, d)
    s2 = await sale(c, lot["id"], pappu["id"], "18", "330", "cash")
    r2 = s2["receipt"]["result"]["sale"]
    assert (r2["buyer_labour_paise"], r2["buyer_transport_paise"]) == ("9000", "13500")
    assert r2["amount_received_paise"] == str(594000 + 9000 + 13500)
    s3 = await sale(c, lot["id"], salim["id"], "10", "320", "credit")
    r3 = s3["receipt"]["result"]["sale"]
    assert (r3["buyer_labour_paise"], r3["buyer_transport_paise"]) == ("5000", "7500")
    totals = ledger_totals()
    assert totals["labour_payable"] == -20000 and totals["transport_payable"] == -30000
    assert (await balances(c, pappu["id"]))["buyer_receivable_paise"] == "0"
    assert (await balances(c, salim["id"]))["buyer_receivable_paise"] == str(423000 + 320000 + 12500)
    assert (await balances(c, farmer["id"]))["farmer_payable_paise"] == str(1322000 - 79300)
    day, lot_problems = await _checks(app, c, lot["id"])
    assert day == []
    assert lot_problems == ["3 sale(s) on this lot are not settled yet."]
    st = await draft_ok(c, "/api/settlements/drafts", {"subject": "lot", "lot_id": lot["id"], "advance_ids": []})
    assert st["preview"]["labour_paise"] == "0" and st["preview"]["net_paise"] == str(1322000 - 79300)
    await confirm_ok(c, st)
    assert (await _checks(app, c, lot["id"]))[1] == []
    all_journals_balanced()


async def test_returned_stock_leaves_buyer_charges_flagged(app: Any, client_factory: Any) -> None:
    c = await fresh(client_factory, BUYER_CHARGES)
    farmer = await c.create_party("Ramesh", ["farmer"], locality="Baldi")
    salim = await c.create_party("Salim", ["buyer"], locality="Azadpur")
    lot = await c.create_lot(farmer["id"], transport_paise="0")
    await sale(c, lot["id"], salim["id"], "30", "100", "credit")
    ret = await draft_ok(c, f"/api/lots/{lot['id']}/returns/drafts", {"quantity": "10", "reason": "unsold"})
    await confirm_ok(c, ret)
    day, lot_problems = await _checks(app, c, lot["id"])
    assert [i["message"] for i in day] == [
        f"Lot {lot['short_ref']}: buyer-paid labour of 5000 paise was not charged to any buyer."
    ]
    assert "Buyer-paid labour of 5000 paise on this lot was not charged to any buyer." in lot_problems
