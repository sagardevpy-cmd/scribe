"""Amendment reversal hook: mirrored journal, stock undo, read models ignore reversed rows, dependents block."""

from __future__ import annotations

import uuid
from typing import Any
from uuid import UUID

from app.context import workspace_transaction
from app.db import execute
from app.domain.ledger import open_business_day, post_journal
from app.domain.money_reversal import reverse_money_event
from app.domain.values import today_kolkata
from app.errors import AppError
from app.identity import Actor
from tests.conftest import ApiClient, superuser_sql
from tests.money_helpers import all_journals_balanced, balances, confirm_ok, draft_ok, ledger_totals, sale


async def _reverse(app: Any, owner: ApiClient, event_id: str) -> None:
    me = (await owner.get("/api/auth/me")).json()["user"]
    actor = Actor(UUID(me["id"]), uuid.uuid4(), False, None, None, None)
    async with workspace_transaction(app.state.engine, actor, UUID(owner.ws)) as (conn, ctx):
        day = await open_business_day(conn, ctx.workspace_id, today_kolkata())
        rev = uuid.uuid4()
        await execute(
            conn,
            "INSERT INTO business_event (workspace_id, id, kind, actor_user_id, idempotency_key, business_day_id, "
            "effective_date, posting_date) VALUES (:ws, :id, 'amendment', :u, :k, :day, :d, :d)",
            {
                "ws": ctx.workspace_id,
                "id": rev,
                "u": ctx.user_id,
                "k": f"amend-{rev}",
                "day": day["id"],
                "d": today_kolkata(),
            },
        )
        lines = await reverse_money_event(conn, ctx, UUID(event_id), rev)
        await post_journal(
            conn, ctx.workspace_id, rev, lines, effective_date=today_kolkata(), posting_date=today_kolkata(), memo="rev"
        )


async def test_reverse_cash_sale_restores_everything(app: Any, owner: ApiClient, farmer: dict[str, Any]) -> None:
    buyer = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    lot = await owner.create_lot(farmer["id"])
    before = ledger_totals()
    s = await sale(owner, lot["id"], buyer["id"], "12", "340", "cash")
    await _reverse(app, owner, s["receipt"]["business_event_id"])
    assert ledger_totals() == {**before, **{k: 0 for k in ledger_totals() if k not in before}}
    assert (await owner.get(f"/api/lots/{lot['id']}")).json()["available_quantity"] == "40"
    summary = (await owner.get("/api/reports/day-summary")).json()
    assert summary["sales"]["full_settlement"]["gross_paise"] == "0"
    assert summary["collections_by_mode"]["cash"] == "0"
    # the replacement sale recomputes commission on live sales only
    s2 = await sale(owner, lot["id"], buyer["id"], "12", "330", "credit")
    assert s2["receipt"]["result"]["sale"]["farmer_fee_paise"] == "23800"
    try:
        await _reverse(app, owner, s["receipt"]["business_event_id"])
        raise AssertionError("double reversal allowed")
    except AppError as exc:
        assert exc.code == "already_reversed"
    all_journals_balanced()


async def test_reverse_blocked_by_dependents_and_settlement_reversal(
    app: Any, owner: ApiClient, farmer: dict[str, Any]
) -> None:
    buyer = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    lot = await owner.create_lot(farmer["id"])
    adv = await draft_ok(
        owner, "/api/advances/drafts", {"farmer_id": farmer["id"], "amount_paise": "50000", "mode": "cash"}
    )
    adv_out = await confirm_ok(owner, adv)
    s = await sale(owner, lot["id"], buyer["id"], "10", "100", "credit")
    col = await draft_ok(
        owner, "/api/collections/drafts", {"party_id": buyer["id"], "amount_paise": "30000", "mode": "cash"}
    )
    col_out = await confirm_ok(owner, col)
    try:
        await _reverse(app, owner, s["receipt"]["business_event_id"])
        raise AssertionError("sale with collections reversed")
    except AppError as exc:
        assert exc.code == "reversal_blocked"
    await _reverse(app, owner, col_out["receipt"]["business_event_id"])
    assert (await balances(owner, buyer["id"]))["buyer_receivable_paise"] == "100000"
    adv_id = adv_out["receipt"]["result"]["advance"]["advance_id"]
    st = await draft_ok(
        owner, "/api/settlements/drafts", {"subject": "lot", "lot_id": lot["id"], "advance_ids": [adv_id]}
    )
    st_out = await confirm_ok(owner, st)
    assert st["preview"]["recovery_paise"] == "50000"
    try:
        await _reverse(app, owner, adv_out["receipt"]["business_event_id"])
        raise AssertionError("recovered advance reversed")
    except AppError as exc:
        assert exc.code == "reversal_blocked"
    await _reverse(app, owner, st_out["receipt"]["business_event_id"])
    assert (await balances(owner, farmer["id"]))["farmer_advance_paise"] == "50000"
    # the same sales can be settled again, recovering the advance once more only because the first was reversed
    st2 = await draft_ok(
        owner, "/api/settlements/drafts", {"subject": "lot", "lot_id": lot["id"], "advance_ids": [adv_id]}
    )
    assert st2["preview"]["recovery_paise"] == "50000" and st2["preview"]["gross_paise"] == "100000"
    await confirm_ok(owner, st2)
    live = superuser_sql(
        "SELECT count(*) FROM advance_recovery r WHERE NOT EXISTS "
        "(SELECT 1 FROM money_reversal m WHERE m.original_event_id = r.business_event_id)"
    )
    assert live == [(1,)]
    b = await balances(owner, farmer["id"])
    assert b["farmer_advance_paise"] == "0"
    all_journals_balanced()


async def test_reverse_additional_arrival(app: Any, owner: ApiClient, farmer: dict[str, Any]) -> None:
    buyer = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    lot = await owner.create_lot(farmer["id"])
    r = await owner.post(f"/api/lots/{lot['id']}/arrivals/drafts", {"quantity": "20", "transport_paise": "0"})
    assert r.status_code == 201, r.text
    arr = await confirm_ok(owner, r.json())
    assert ledger_totals()["labour_payable"] == -30000
    s = await sale(owner, lot["id"], buyer["id"], "45", "10", "credit")
    try:
        await _reverse(app, owner, arr["receipt"]["business_event_id"])
        raise AssertionError("arrival reversed although its stock was sold")
    except AppError as exc:
        assert exc.code == "reversal_blocked"
    await _reverse(app, owner, s["receipt"]["business_event_id"])
    await _reverse(app, owner, arr["receipt"]["business_event_id"])
    assert (await owner.get(f"/api/lots/{lot['id']}")).json()["available_quantity"] == "40"
    assert ledger_totals()["labour_payable"] == -20000
    assert (await balances(owner, farmer["id"]))["farmer_payable_paise"] == "-20000"
    all_journals_balanced()


async def test_intake_correction_nets_received_quantity(app: Any, owner: ApiClient, farmer: dict[str, Any]) -> None:
    lot = await owner.create_lot(farmer["id"], quantity="40")
    receipt = superuser_sql("SELECT id FROM confirmation_receipt WHERE kind = 'lot_intake'")[0][0]
    r = await owner.post(
        "/api/amendments/drafts",
        {
            "target_kind": "lot_intake",
            "target_id": str(receipt),
            "replacement": {"quantity": "35"},
            "reason": "miscount",
        },
    )
    assert r.status_code == 201, r.text
    assert (await owner.confirm(r.json())).status_code == 200
    got = (await owner.get(f"/api/lots/{lot['id']}")).json()
    assert (got["received_quantity"], got["available_quantity"]) == ("35", "35")
    listed = next(x for x in (await owner.get("/api/lots")).json()["items"] if x["id"] == lot["id"])
    assert (listed["received_quantity"], listed["available_quantity"]) == ("35", "35")
    # a reversed sale (amend_in) and a reversed return (amend_out without arrival) do not change received
    buyer = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    s = await sale(owner, lot["id"], buyer["id"], "5", "10", "credit")
    ret = await draft_ok(owner, f"/api/lots/{lot['id']}/returns/drafts", {"quantity": "5", "reason": "unsold"})
    ret_out = await confirm_ok(owner, ret)
    got = (await owner.get(f"/api/lots/{lot['id']}")).json()
    assert (got["received_quantity"], got["available_quantity"]) == ("35", "25")
    await _reverse(app, owner, s["receipt"]["business_event_id"])
    await _reverse(app, owner, ret_out["receipt"]["business_event_id"])
    got = (await owner.get(f"/api/lots/{lot['id']}")).json()
    assert (got["received_quantity"], got["available_quantity"]) == ("35", "35")


async def _commission_total() -> int:
    return -ledger_totals().get("commission_income", 0)


async def test_reversal_trues_up_commission_both_sides(app: Any, client_factory: Any) -> None:
    from tests.test_accounting_fixtures import charges, fresh

    c = await fresh(client_factory, charges("both", "5", "5"))
    farmer = await c.create_party("Ramesh", ["farmer"], locality="Baldi")
    b1 = await c.create_party("Salim", ["buyer"], locality="Azadpur")
    b2 = await c.create_party("Pappu", ["buyer"], locality="Azadpur")
    lot = await c.create_lot(farmer["id"], transport_paise=None)
    s1 = await sale(c, lot["id"], b1["id"], "1", "10", "credit")
    await sale(c, lot["id"], b2["id"], "1", "10", "credit")
    fees = superuser_sql("SELECT farmer_fee_paise, buyer_fee_paise FROM sale ORDER BY created_at")
    assert fees == [(100, 100), (0, 0)]
    # reversing S1 leaves Rs 10 live gross: policy 5% = 0.50 -> Rs 1 per side, but S2 posted 0 -> true up +Rs 1
    await _reverse(app, c, s1["receipt"]["business_event_id"])
    assert await _commission_total() == 200
    assert sorted(superuser_sql("SELECT side, amount_paise FROM commission_adjustment")) == [
        ("buyer", 100),
        ("farmer", 100),
    ]
    assert (await balances(c, farmer["id"]))["farmer_payable_paise"] == str(1000 - 100)
    assert (await balances(c, b2["id"]))["buyer_receivable_paise"] == "1100"
    debts = (await c.get(f"/api/parties/{b2['id']}/ledger")).json()["debts"]
    assert sorted((d["debt_type"], d["outstanding_paise"]) for d in debts) == [
        ("commission_true_up", "100"),
        ("sale", "1000"),
    ]
    # the next sale's delta counts the true-up: cumulative Rs 20 x 5% = Rs 1, already posted -> delta 0
    s3 = await sale(c, lot["id"], b2["id"], "1", "10", "credit")
    assert s3["receipt"]["result"]["sale"]["farmer_fee_paise"] == "0"
    assert await _commission_total() == 200
    s4 = await sale(c, lot["id"], b2["id"], "1", "10", "credit")
    assert s4["receipt"]["result"]["sale"]["farmer_fee_paise"] == "100"
    st = await draft_ok(c, "/api/settlements/drafts", {"subject": "lot", "lot_id": lot["id"], "advance_ids": []})
    assert st["preview"]["farmer_fee_paise"] == "200" and st["preview"]["net_paise"] == str(3000 - 200)
    await confirm_ok(c, st)
    assert (await balances(c, farmer["id"]))["farmer_payable_paise"] == "2800"
    assert superuser_sql("SELECT count(*) FROM settlement_item WHERE item_type = 'commission_adjustment'") == [(1,)]
    all_journals_balanced()


async def test_reversal_true_up_down_becomes_credit(app: Any, client_factory: Any) -> None:
    from tests.test_accounting_fixtures import charges, fresh

    c = await fresh(client_factory, charges("both", "5", "5"))
    farmer = await c.create_party("Ramesh", ["farmer"], locality="Baldi")
    b1 = await c.create_party("Salim", ["buyer"], locality="Azadpur")
    lot = await c.create_lot(farmer["id"], transport_paise=None)
    sales = [await sale(c, lot["id"], b1["id"], "1", "10", "credit") for _ in range(3)]
    assert [r[0] for r in superuser_sql("SELECT farmer_fee_paise FROM sale ORDER BY created_at")] == [100, 0, 100]
    # reversing the middle sale leaves Rs 20 (policy Rs 1) with Rs 2 posted -> true down Rs 1 per side
    await _reverse(app, c, sales[1]["receipt"]["business_event_id"])
    assert await _commission_total() == 200
    b = await balances(c, b1["id"])
    assert b["buyer_receivable_paise"] == str(2000 + 200) and b["party_credit_paise"] == "100"
    assert (await balances(c, farmer["id"]))["farmer_payable_paise"] == str(2000 - 100)
    all_journals_balanced()


async def test_golden_sale_reversal_needs_no_true_up(app: Any, owner: ApiClient, farmer: dict[str, Any]) -> None:
    salim = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    pappu = await owner.create_party("Pappu", ["buyer"], locality="Azadpur")
    gupta = await owner.create_party("Gupta", ["buyer"], locality="Azadpur")
    lot = await owner.create_lot(farmer["id"])
    s1 = await sale(owner, lot["id"], salim["id"], "12", "340", "credit")
    await sale(owner, lot["id"], pappu["id"], "18", "330", "cash")
    await sale(owner, lot["id"], gupta["id"], "10", "320", "credit")
    assert await _commission_total() == 79300
    await _reverse(app, owner, s1["receipt"]["business_event_id"])
    # 6% of 9,140 = 548.40 -> 548 = 356 + 192 already posted
    assert await _commission_total() == 54800
    assert superuser_sql("SELECT count(*) FROM commission_adjustment") == [(0,)]
    s = await sale(owner, lot["id"], salim["id"], "12", "340", "credit")
    assert s["receipt"]["result"]["sale"]["farmer_fee_paise"] == "24500"
    assert await _commission_total() == 79300
    all_journals_balanced()
