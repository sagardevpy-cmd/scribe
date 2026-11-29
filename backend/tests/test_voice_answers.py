"""Voice answer layer: every number is server-computed and must equal the reports and the settlement preview.
Fixtures are synthetic (the golden fixture day: 13,220 gross / 793 fee / 200 labour / 2,000 recovery / 10,227 net)."""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable
from typing import Any
from uuid import UUID

import pytest

from app.errors import AppError
from app.identity import Actor
from app.voice import answers
from tests.conftest import ApiClient, superuser_sql
from tests.money_helpers import balances, confirm_ok, draft_ok, opening, sale

NEG_RUPEE = re.compile(r"-\s*₹")
NOT_FOUND = {"found": False, "amounts": []}


async def _actor(c: ApiClient) -> Actor:
    me = (await c.get("/api/auth/me")).json()["user"]
    return Actor(UUID(me["id"]), uuid.uuid4(), False, None, None, None)


def _texts(*outs: dict[str, Any]) -> list[str]:
    return [o[k] for o in outs for k in ("text_hi", "text_en")]


def _clean(out: dict[str, Any]) -> dict[str, Any]:
    for t in _texts(out):
        assert not NEG_RUPEE.search(t), t
        assert len(t.split("\n")) <= 3, t
    assert out["facts"], out
    for f in out["facts"]:
        assert not NEG_RUPEE.search(f), f
    for a in out["data"]["amounts"]:
        assert a["paise"].isdigit() and a["display"] == answers.inr(a["paise"]), a
        assert a["direction"] in (None, "to_pay", "to_receive", "nil", "in", "out"), a
    return out


def _amt(out: dict[str, Any], key: str) -> tuple[str, str | None]:
    a = next(a for a in out["data"]["amounts"] if a["key"] == key)
    return a["paise"], a["direction"]


class Day:
    def __init__(self, app: Any, owner: ApiClient):
        self.app, self.c = app, owner

    async def ask(
        self, fn: Callable[..., Any], *args: Any, actor: Actor | None = None, ws: str | None = None, **kw: Any
    ):
        a = actor or await _actor(self.c)
        return _clean(await fn(self.app.state.engine, a, UUID(ws or self.c.ws), *args, **kw))


async def _golden(owner: ApiClient, *, settle: bool) -> dict[str, Any]:
    ramesh = await owner.create_party("Ramesh", ["farmer"], locality="Baldi")
    salim = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    pappu = await owner.create_party("Pappu", ["buyer"], locality="Azadpur")
    gupta = await owner.create_party("Gupta", ["buyer"], locality="Azadpur")
    await opening(owner, ramesh["id"], "farmer_advance", "200000")
    await opening(owner, salim["id"], "buyer_receivable", "650000")
    lot = await owner.create_lot(ramesh["id"], advance_context={"kind": "existing"}, transport_paise="0")
    await sale(owner, lot["id"], salim["id"], "12", "340", "credit")
    await sale(owner, lot["id"], pappu["id"], "18", "330", "cash")
    await sale(owner, lot["id"], gupta["id"], "10", "320", "credit")
    adv = superuser_sql("SELECT id::text FROM advance WHERE source = 'opening'")[0][0]
    out = {"ramesh": ramesh, "salim": salim, "pappu": pappu, "gupta": gupta, "lot": lot, "adv": adv}
    if settle:
        d = await draft_ok(
            owner, "/api/settlements/drafts", {"subject": "lot", "lot_id": lot["id"], "advance_ids": [adv]}
        )
        out["settlement"] = (await confirm_ok(owner, d))["receipt"]["result"]["settlement"]
    return out


async def test_farmer_payable_provisional_equals_posted_settlement(app: Any, owner: ApiClient) -> None:
    day = Day(app, owner)
    g = await _golden(owner, settle=False)
    fp = await day.ask(answers.farmer_payable, g["ramesh"]["id"])
    prov = fp["data"]["provisional"]
    assert fp["data"]["settled"] is False
    assert (prov["gross_paise"], prov["farmer_fee_paise"], prov["labour_paise"], prov["transport_paise"]) == (
        "1322000",
        "79300",
        "20000",
        "0",
    )
    assert (prov["recovery_paise"], prov["net_paise"], prov["advance_remaining_paise"]) == ("200000", "1022700", "0")
    assert fp["data"]["owed_after_settlement_paise"] == "1022700"
    ref = g["lot"]["short_ref"]
    assert _amt(fp, "owed") == ("1022700", "to_pay") and _amt(fp, f"lot_{ref}.net") == ("1022700", "to_pay")
    assert _amt(fp, f"lot_{ref}.gross") == ("1322000", None) and _amt(fp, f"lot_{ref}.commission")[0] == "79300"
    assert _amt(fp, f"lot_{ref}.labour")[0] == "20000" and _amt(fp, f"lot_{ref}.advance_recovery")[0] == "200000"
    assert f"Lot {ref} sale to Salim: 12 crate × ₹340 = ₹4,080" in fp["facts"]
    assert any("NOT settled yet" in f for f in fp["facts"])
    assert "Total owed after settlement and payouts ₹10,227 to_pay Ramesh (F-101)" in fp["facts"]
    assert f"Lot {ref} provisional net ₹10,227 to_pay Ramesh (F-101)" in fp["facts"]
    assert f"Lot {ref} farmer commission ₹793" in fp["facts"] and f"Lot {ref} gross sales ₹13,220" in fp["facts"]
    assert [s["quantity"] for s in prov["lots"][0]["sales"]] == ["12", "18", "10"]
    assert "Settle nahi hua — anumaan" in fp["text_hi"] and "Not settled yet — estimate" in fp["text_en"]
    assert "12×₹340 + 18×₹330 + 10×₹320 = ₹13,220" in fp["text_hi"]
    assert "Ramesh ko dena hai ₹10,227" in fp["text_hi"] and "to pay Ramesh ₹10,227" in fp["text_en"]
    assert "commission ₹793" in fp["text_hi"] and "hamali ₹200" in fp["text_hi"] and "₹2,000" in fp["text_hi"]
    assert superuser_sql("SELECT count(*) FROM settlement")[0][0] == 0  # answering never posts

    # The provisional figure equals the settlement preview and what the confirmed settlement posts.
    d = await draft_ok(
        owner, "/api/settlements/drafts", {"subject": "lot", "lot_id": g["lot"]["id"], "advance_ids": [g["adv"]]}
    )
    for key in ("gross_paise", "farmer_fee_paise", "labour_paise", "transport_paise", "recovery_paise", "net_paise"):
        assert d["preview"][key] == prov[key], key
    assert prov["lots"][0]["advance_ids"] == [g["adv"]]
    posted = (await confirm_ok(owner, d))["receipt"]["result"]["settlement"]
    for key in ("gross_paise", "farmer_fee_paise", "labour_paise", "recovery_paise", "net_paise"):
        assert posted[key] == prov[key], key

    after = await day.ask(answers.farmer_payable, g["ramesh"]["id"])
    assert after["data"]["settled"] is True and after["data"]["provisional"] is None
    assert (
        after["data"]["owed_after_settlement_paise"]
        == (await balances(owner, g["ramesh"]["id"]))["farmer_payable_paise"]
        == "1022700"
    )
    assert "Ramesh ko dena hai ₹10,227" in after["text_hi"]
    fp_rows = (await owner.get("/api/reports/farmer-payables")).json()["items"]
    assert next(r for r in fp_rows if r["party_id"] == g["ramesh"]["id"])["farmer_payable_paise"] == "1022700"
    lot_only = await day.ask(answers.farmer_payable, g["ramesh"]["id"], lot_id=g["lot"]["id"])
    assert "settle ho chuka (net ₹10,227)" in lot_only["text_hi"]

    # A payout reduces what is still owed.
    p = await draft_ok(
        owner, "/api/payouts/drafts", {"farmer_id": g["ramesh"]["id"], "amount_paise": "500000", "mode": "cash"}
    )
    await confirm_ok(owner, p)
    paid = await day.ask(answers.farmer_payable, g["ramesh"]["id"])
    assert paid["data"]["owed_after_settlement_paise"] == "522700"
    assert "Ramesh ko dena hai ₹5,227" in paid["text_hi"]


async def test_farmer_payable_reports_unsold_stock_and_partial_sale(app: Any, owner: ApiClient) -> None:
    day = Day(app, owner)
    farmer = await owner.create_party("Mohan", ["farmer"])
    buyer = await owner.create_party("Salim", ["buyer"])
    lot = await owner.create_lot(farmer["id"])
    await sale(owner, lot["id"], buyer["id"], "12", "340", "credit")
    fp = await day.ask(answers.farmer_payable, farmer["id"])
    assert fp["data"]["unsold"] == [{"lot_ref": lot["short_ref"], "crop": "Tomato", "remaining": "28", "unit": "crate"}]
    assert "Maal baaki Tomato 28 crate." in fp["text_hi"] and "Unsold stock Tomato 28 crate." in fp["text_en"]
    d = await draft_ok(owner, "/api/settlements/drafts", {"subject": "lot", "lot_id": lot["id"]})
    assert d["preview"]["net_paise"] == fp["data"]["provisional"]["net_paise"]


async def test_multi_lot_provisional_matches_sequential_settlements(app: Any, owner: ApiClient) -> None:
    day = Day(app, owner)
    farmer = await owner.create_party("Kishan", ["farmer"])
    buyer = await owner.create_party("Salim", ["buyer"])
    await opening(owner, farmer["id"], "farmer_advance", "500000")
    lot1 = await owner.create_lot(farmer["id"], advance_context={"kind": "existing"})
    lot2 = await owner.create_lot(farmer["id"], crop="Onion", advance_context={"kind": "existing"})
    await sale(owner, lot1["id"], buyer["id"], "10", "300", "credit")
    await sale(owner, lot2["id"], buyer["id"], "10", "400", "credit")
    prov = (await day.ask(answers.farmer_payable, farmer["id"]))["data"]["provisional"]
    assert [x["lot_ref"] for x in prov["lots"]] == [lot1["short_ref"], lot2["short_ref"]]
    # the 5,000 advance is larger than lot 1's proceeds, so recovery spans both lots
    assert prov["lots"][0]["net_paise"] == "0" and all(int(x["recovery_paise"]) > 0 for x in prov["lots"])

    posted = []
    for lot in (lot1, lot2):
        outstanding = await _outstanding(app, owner, farmer["id"])
        d = await draft_ok(
            owner, "/api/settlements/drafts", {"subject": "lot", "lot_id": lot["id"], "advance_ids": outstanding}
        )
        posted.append((await confirm_ok(owner, d))["receipt"]["result"]["settlement"])
    for got, want in zip(posted, prov["lots"], strict=True):
        for key in ("gross_paise", "farmer_fee_paise", "labour_paise", "recovery_paise", "net_paise"):
            assert got[key] == want[key], key
    bal = await balances(owner, farmer["id"])
    assert bal["farmer_payable_paise"] == prov["farmer_payable_after_paise"]
    assert bal["farmer_advance_paise"] == prov["advance_remaining_paise"]


async def _outstanding(app: Any, owner: ApiClient, farmer_id: str) -> list[str]:
    from app.context import workspace_transaction
    from app.domain.accounting import outstanding_advances

    async with workspace_transaction(app.state.engine, await _actor(owner), UUID(owner.ws)) as (conn, _):
        return [a["advance_id"] for a in await outstanding_advances(conn, UUID(farmer_id))]


async def test_buyer_due_matches_report(app: Any, owner: ApiClient) -> None:
    day = Day(app, owner)
    g = await _golden(owner, settle=True)
    c = await draft_ok(
        owner, "/api/collections/drafts", {"party_id": g["salim"]["id"], "amount_paise": "500000", "mode": "cash"}
    )
    await confirm_ok(owner, c)
    due = await day.ask(answers.buyer_due, g["salim"]["id"])
    rows = (await owner.get("/api/reports/buyer-dues")).json()["items"]
    row = next(r for r in rows if r["party_id"] == g["salim"]["id"])
    assert due["data"]["buyer_receivable_paise"] == row["buyer_receivable_paise"] == "558000"
    assert _amt(due, "due") == ("558000", "to_receive")
    assert any(f.startswith("Buyer due ₹5,580 to_receive Salim (") for f in due["facts"])
    assert "Salim se lena hai ₹5,580" in due["text_hi"] and "To receive from Salim ₹5,580" in due["text_en"]
    assert "12 crate×₹340" in due["text_hi"] and "₹5,000 nakad" in due["text_hi"]
    assert due["data"]["recent_collections"][0]["amount_paise"] == "500000"
    gupta = await day.ask(answers.buyer_due, g["gupta"]["id"])
    assert "No collections recorded yet." in gupta["text_en"] and gupta["data"]["buyer_receivable_paise"] == "320000"
    # a farmer is not a buyer
    assert (await day.ask(answers.buyer_due, g["ramesh"]["id"]))["data"] == NOT_FOUND


async def test_lot_status_matches_stock_report(app: Any, owner: ApiClient) -> None:
    day = Day(app, owner)
    g = await _golden(owner, settle=False)
    before = await day.ask(answers.lot_status, g["lot"]["id"])
    assert before["data"]["unsettled_sales"] == 3 and "3 bikri settle baaki" in before["text_hi"]
    d = await draft_ok(
        owner, "/api/settlements/drafts", {"subject": "lot", "lot_id": g["lot"]["id"], "advance_ids": [g["adv"]]}
    )
    await confirm_ok(owner, d)
    st = await day.ask(answers.lot_status, g["lot"]["id"])
    stock = (await owner.get("/api/reports/lot-stock")).json()["items"]
    row = next(r for r in stock if r["lot_id"] == g["lot"]["id"])
    for k in ("received", "sold", "returned", "remaining"):
        assert st["data"]["quantities"][k] == row[k]
    assert (row["received"], row["sold"], row["remaining"]) == ("40", "40", "0")
    assert [(s["buyer"], s["quantity"], s["gross_paise"]) for s in st["data"]["sales"]] == [
        ("Salim", "12", "408000"),
        ("Pappu", "18", "594000"),
        ("Gupta", "10", "320000"),
    ]
    assert "Salim 12×₹340, Pappu 18×₹330, Gupta 10×₹320" in st["text_hi"]
    assert "aaya 40 crate, bika 40, wapas 0, baaki 0" in st["text_hi"]
    assert "= ₹13,220" in st["text_hi"] and "hamali ₹200" in st["text_hi"]
    assert "settle ho gaya (net ₹10,227)" in st["text_hi"] and st["data"]["settled"] is True
    found = await answers.find_lots(
        app.state.engine, await _actor(owner), UUID(owner.ws), lot_ref=g["lot"]["short_ref"]
    )
    assert [x["id"] for x in found] == [g["lot"]["id"]]


async def test_day_summary_commission_cash_match_reports(app: Any, owner: ApiClient) -> None:
    day = Day(app, owner)
    g = await _golden(owner, settle=True)
    c = await draft_ok(
        owner, "/api/collections/drafts", {"party_id": g["salim"]["id"], "amount_paise": "500000", "mode": "cash"}
    )
    await confirm_ok(owner, c)
    rep = (await owner.get("/api/reports/day-summary")).json()
    ds = await day.ask(answers.day_summary)
    assert ds["data"]["sales_value_paise"] == rep["sales"]["full_settlement"]["gross_paise"] == "1322000"
    assert ds["data"]["sales_count"] == 3
    assert ds["data"]["commission_paise"] == rep["commission_accrued_paise"] == "79300"
    assert ds["data"]["collected_paise"] == str(sum(int(v) for v in rep["collections_by_mode"].values())) == "1094000"
    assert ds["data"]["arrivals"] == {"count": 1, "by_unit": {"crate": "40"}}
    money = rep["money_by_account"]
    assert ds["data"]["net_movement_paise"] == str(
        sum(int(m["inflow_paise"]) - int(m["outflow_paise"]) for m in money.values())
    )
    assert _amt(ds, "day.commission") == ("79300", None) and _amt(ds, "day.sales_value") == ("1322000", None)
    assert _amt(ds, "day.net_movement") == (ds["data"]["net_movement_paise"], "in")
    assert "3 bikri ₹13,220" in ds["text_hi"] and "commission ₹793" in ds["text_hi"]
    assert "1 aamad (40 crate)" in ds["text_hi"] and "Vasooli ₹10,940" in ds["text_hi"]

    com = await day.ask(answers.commission, "today")
    crep = (await owner.get("/api/reports/commission")).json()
    assert com["data"]["commission_paise"] == crep["posted_commission_income_paise"] == "79300"
    assert "Aaj ka commission ₹793" in com["text_hi"]
    for period in ("week", "month"):
        assert int((await day.ask(answers.commission, period))["data"]["commission_paise"]) >= 79300
    assert (await day.ask(answers.commission, "year"))["data"] == NOT_FOUND

    cash = await day.ask(answers.cash_position)
    cpos = (await owner.get("/api/reports/cash-position")).json()["accounts"]
    for m in ("cash", "upi", "bank"):
        assert cash["data"]["by_mode"][m]["inflow_paise"] == cpos[m]["inflow_paise"]
        assert cash["data"]["by_mode"][m]["outflow_paise"] == cpos[m]["outflow_paise"]
    assert cash["data"]["money_in_paise"] == "1094000"
    assert "aaya ₹10,940 (nakad ₹10,940)" in cash["text_hi"] and "Opening" in cash["text_hi"]


async def test_party_statement_summary(app: Any, owner: ApiClient) -> None:
    day = Day(app, owner)
    g = await _golden(owner, settle=True)
    st = await day.ask(answers.party_statement_summary, g["ramesh"]["id"], days=7)
    assert st["data"]["closing_paise"] == "1022700"
    assert (
        int(st["data"]["opening_paise"]) + int(st["data"]["credits_paise"]) - int(st["data"]["debits_paise"]) == 1022700
    )
    assert "Ab Ramesh ko dena hai ₹10,227" in st["text_hi"]
    assert _amt(st, "statement.closing") == ("1022700", "to_pay")
    if st["data"]["from"] > "2026-11-01":
        assert st["data"]["opening_paise"] == "-200000"
        assert "Ramesh se lena hai ₹2,000" in st["text_hi"]
    salim = await day.ask(answers.party_statement_summary, g["salim"]["id"], days=60)
    assert salim["data"]["closing_paise"] == "-1058000"
    assert "Ab Salim se lena hai ₹10,580" in salim["text_hi"]


async def test_texts_never_carry_minus_and_amounts_are_indian_grouped(app: Any, owner: ApiClient) -> None:
    day = Day(app, owner)
    g = await _golden(owner, settle=False)
    outs = [
        await day.ask(answers.farmer_payable, g["ramesh"]["id"]),
        await day.ask(answers.buyer_due, g["salim"]["id"]),
        await day.ask(answers.lot_status, g["lot"]["id"]),
        await day.ask(answers.day_summary),
        await day.ask(answers.commission, "month"),
        await day.ask(answers.cash_position),
        await day.ask(answers.party_statement_summary, g["ramesh"]["id"]),
        await day.ask(answers.party_statement_summary, g["salim"]["id"]),
    ]
    for t in _texts(*outs):
        assert not NEG_RUPEE.search(t), t
    assert answers.inr(12500000) == "₹1,25,000" and answers.inr(1484000) == "₹14,840" and answers.inr(-50) == "₹0.50"


async def test_view_reports_required_for_business_totals(
    app: Any, owner: ApiClient, client_factory: Callable[..., ApiClient]
) -> None:
    day = Day(app, owner)
    g = await _golden(owner, settle=False)
    invite = (await owner.post("/api/invites", {"phone": "+919800000002", "role_preset": "sales"})).json()
    staff = client_factory()
    await staff.login("+919800000002")
    assert (await staff.post(f"/api/invites/{invite['token']}/accept", ws=False)).status_code == 200
    actor = await _actor(staff)
    for fn, args in ((answers.day_summary, ()), (answers.commission, ("today",)), (answers.cash_position, ())):
        out = await day.ask(fn, *args, actor=actor)
        assert out["data"] == {"refused": "view_reports", "amounts": []} and "Sorry" in out["text_en"]
    fp = await day.ask(answers.farmer_payable, g["ramesh"]["id"], actor=actor)
    assert fp["data"]["owed_after_settlement_paise"] == "1022700"


async def test_cross_workspace_isolation(app: Any, owner: ApiClient, client_factory: Callable[..., ApiClient]) -> None:
    day = Day(app, owner)
    g = await _golden(owner, settle=True)
    other = client_factory()
    await other.login("+919811111111")
    await other.create_workspace("Verma Traders")
    b = await _actor(other)
    # Another business's ids resolve to nothing under the other workspace's scope.
    assert (await day.ask(answers.farmer_payable, g["ramesh"]["id"], actor=b, ws=other.ws))["data"] == NOT_FOUND
    assert (await day.ask(answers.buyer_due, g["salim"]["id"], actor=b, ws=other.ws))["data"] == NOT_FOUND
    assert (await day.ask(answers.lot_status, g["lot"]["id"], actor=b, ws=other.ws))["data"] == NOT_FOUND
    st = await day.ask(answers.party_statement_summary, g["ramesh"]["id"], actor=b, ws=other.ws)
    assert st["data"] == NOT_FOUND
    ds = await day.ask(answers.day_summary, actor=b, ws=other.ws)
    assert ds["data"]["sales_value_paise"] == "0" and ds["data"]["arrivals"]["count"] == 0
    assert (await day.ask(answers.commission, "month", actor=b, ws=other.ws))["data"]["commission_paise"] == "0"
    assert await answers.find_lots(app.state.engine, b, UUID(other.ws), lot_ref=g["lot"]["short_ref"]) == []
    # A non-member cannot select the first business at all.
    with pytest.raises(AppError) as exc:
        await answers.day_summary(app.state.engine, b, UUID(owner.ws))
    assert exc.value.status == 404


async def _snap(app: Any, c: ApiClient, limit: int = 25, ws: str | None = None, **kw: Any) -> dict[str, Any]:
    from app.context import workspace_transaction

    actor = await _actor(c)
    async with workspace_transaction(app.state.engine, actor, UUID(ws or c.ws)) as (conn, _):
        snap = await answers.snapshot(conn, UUID(ws or c.ws), actor, limit, **kw)
    text = json.dumps(snap, ensure_ascii=False)
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", text), "no ids in context"
    return snap


def _size(snap: dict[str, Any]) -> int:
    rest = {k: v for k, v in snap.items() if k != "text"}
    return len(json.dumps(rest, ensure_ascii=False, separators=(",", ":")))


async def test_snapshot_context_matches_ledger(app: Any, owner: ApiClient) -> None:
    g = await _golden(owner, settle=False)
    snap = await _snap(app, owner)
    assert snap["business_date"] and snap["settings"]["conversions"] == []
    text = snap["text"]
    assert f"Business date {snap['business_date']} (Asia/Kolkata)" in text
    assert "Conversions: none recorded (never assume one)" in text
    assert "Ramesh [farmer] Baldi: ₹10,227 to_pay (payable ₹12,227, advance ₹2,000)" in text
    assert "Salim [buyer] Azadpur: ₹10,580 to_receive (due ₹10,580)" in text
    assert (
        f"{g['lot']['short_ref']} Ramesh (F-101) Tomato: received 40 crate, sold 40, returned 0, available 0 crate"
        in text
    )
    assert "sales Salim 12@₹340, Pappu 18@₹330, Gupta 10@₹320; gross ₹13,220; costs labour paid by farmer ₹200" in text
    assert "3 sale(s) ₹13,220" in text and "commission ₹793" in text
    # engine form, and the (conn, workspace_id, actor) order, give the same snapshot
    actor = await _actor(owner)
    via_engine = await answers.snapshot(app.state.engine, actor, UUID(owner.ws))
    assert via_engine == snap
    assert snap["settings"]["charges"]["commission"]["farmer_percent"] == "6"
    assert snap["settings"]["charges"]["transport"]["basis"] == "per_lot_confirmed"
    assert "crate" in snap["settings"]["units"]
    by_name = {p["name"]: p for p in snap["parties"]}
    # Ramesh: payable 12,227 less advance 2,000 -> the business owes 10,227 net
    assert by_name["Ramesh"]["position"] == {"paise": "1022700", "display": "₹10,227", "direction": "to_pay"}
    assert by_name["Ramesh"]["balances"] == {"farmer_payable_paise": "1222700", "advance_outstanding_paise": "200000"}
    assert by_name["Salim"]["position"] == {"paise": "1058000", "display": "₹10,580", "direction": "to_receive"}
    assert by_name["Pappu"]["position"]["direction"] == "nil"
    (lot,) = snap["open_lots"]
    assert (lot["ref"], lot["received"], lot["sold"], lot["available"]) == (g["lot"]["short_ref"], "40", "40", "0")
    assert [(s["buyer"], s["qty"], s["rate_rupees"]) for s in lot["sales"]] == [
        ("Salim", "12", "340"),
        ("Pappu", "18", "330"),
        ("Gupta", "10", "320"),
    ]
    assert lot["gross_paise"] == "1322000" and lot["costs"] == {"labour_farmer_paise": "20000"}
    assert lot["unsettled_sales"] == 3 and lot["settled"] is False
    rep = (await owner.get("/api/reports/day-summary")).json()
    assert snap["today"]["commission_paise"] == rep["commission_accrued_paise"] == "79300"
    assert snap["today"]["sales_value_paise"] == "1322000"
    assert snap["totals"] == {"parties": 4, "open_lots": 1} and snap["shown"] == {"parties": 4, "open_lots": 1}


async def test_snapshot_limits_size_capability_and_isolation(
    app: Any, owner: ApiClient, client_factory: Callable[..., ApiClient]
) -> None:
    await _golden(owner, settle=True)
    small = await _snap(app, owner, limit=2)
    assert len(small["parties"]) == 2 and small["totals"]["parties"] == 4
    full = await _snap(app, owner)
    cap = max(len(full["text"]), _size(full)) - 1
    tiny = await _snap(app, owner, max_chars=cap)
    assert len(tiny["parties"]) < 4 and tiny["shown"]["parties"] == len(tiny["parties"])
    assert len(tiny["text"]) <= cap and _size(tiny) <= cap
    assert tiny["totals"]["parties"] == 4
    assert len(full["text"]) <= 20000 and _size(full) <= 20000
    assert full["open_lots"][0]["settled"] is True and full["open_lots"][0]["unsettled_sales"] == 0

    invite = (await owner.post("/api/invites", {"phone": "+919800000002", "role_preset": "sales"})).json()
    staff = client_factory()
    await staff.login("+919800000002")
    assert (await staff.post(f"/api/invites/{invite['token']}/accept", ws=False)).status_code == 200
    staff.ws = owner.ws
    s = await _snap(app, staff)
    assert s["today"] == {"business_date": s["business_date"], "refused": "view_reports"} and s["role"] == "sales"
    assert "business totals hidden (needs view_reports)" in s["text"]
    assert {p["name"] for p in s["parties"]} == {"Ramesh", "Salim", "Pappu", "Gupta"}

    other = client_factory()
    await other.login("+919811111111")
    await other.create_workspace("Verma Traders")
    o = await _snap(app, other)
    assert o["parties"] == [] and o["open_lots"] == [] and o["today"]["sales_value_paise"] == "0"
    with pytest.raises(AppError):
        await _snap(app, other, ws=owner.ws)


async def test_snapshot_aliases_and_conversions(app: Any, owner: ApiClient) -> None:
    from app.context import workspace_transaction

    await owner.create_party("Ramesh", ["farmer"], original_script_name="रमेश", aliases=["Ramu"])
    r = await owner.post(
        "/api/unit-conversions", {"from_unit": "crate", "to_unit": "kg", "factor": "20", "provenance": "weighed"}
    )
    assert r.status_code == 201, r.text
    actor = await _actor(owner)
    async with workspace_transaction(app.state.engine, actor, UUID(owner.ws)) as (conn, _):
        snap = await answers.snapshot(conn, UUID(owner.ws), actor)  # tolerated argument order
    (p,) = snap["parties"]
    assert p["original_script_name"] == "रमेश" and p.get("aliases") == ["Ramu"]
    assert "Ramesh / रमेश aka Ramu [farmer]" in snap["text"]
    assert snap["settings"]["conversions"][0]["factor"] == "20"
    assert "1 crate = 20 kg" in snap["text"]
