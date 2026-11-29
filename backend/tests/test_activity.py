"""Read-only day activity feed (D40): items, order, totals = day-summary, kind filter, pagination, isolation."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from app.domain.values import today_kolkata
from tests.conftest import ApiClient, superuser_sql
from tests.money_helpers import confirm_ok, draft_ok, opening, sale
from tests.test_s4_dayclose import add_staff, close_draft


def _url(c: ApiClient, ws: str | None = None) -> str:
    return f"/api/workspaces/{ws or c.ws}/activity"


async def _feed(c: ApiClient, **params: Any) -> dict[str, Any]:
    r = await c.get(_url(c), ws=False, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _counts() -> dict[str, int]:
    tables = ("business_event", "journal", "journal_line", "payment", "settlement", "draft")
    return {t: superuser_sql(f"SELECT count(*) FROM {t}")[0][0] for t in tables}


async def _golden_day(owner: ApiClient) -> dict[str, Any]:
    """Golden fixture day (13,220 gross / 793 fee / 200 labour / 2,000 recovery / 10,227 net) plus one of each
    money movement and a returned-and-closed lot."""
    ramesh = await owner.create_party("Ramesh", ["farmer"], locality="Baldi")
    kishan = await owner.create_party("Kishan", ["farmer"], locality="Narela")
    salim = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    pappu = await owner.create_party("Pappu", ["buyer"], locality="Azadpur")
    gupta = await owner.create_party("Gupta", ["buyer"], locality="Azadpur")
    await opening(owner, ramesh["id"], "farmer_advance", "200000")
    await opening(owner, salim["id"], "buyer_receivable", "650000")

    lot = await owner.create_lot(ramesh["id"], advance_context={"kind": "existing"})
    lot2 = await owner.create_lot(
        kishan["id"], crop="Onion", quantity="10", advance_context={"kind": "new_cash", "amount_paise": "50000"}
    )
    s1 = await sale(owner, lot["id"], salim["id"], "12", "340", "credit")
    s2 = await sale(owner, lot["id"], pappu["id"], "18", "330", "cash")
    s3 = await sale(owner, lot["id"], gupta["id"], "10", "320", "credit")
    adv = superuser_sql("SELECT id::text FROM advance WHERE source = 'opening'")[0][0]
    d = await draft_ok(owner, "/api/settlements/drafts", {"subject": "lot", "lot_id": lot["id"], "advance_ids": [adv]})
    settle = await confirm_ok(owner, d)
    collect_draft = await draft_ok(
        owner, "/api/collections/drafts", {"party_id": salim["id"], "amount_paise": "500000", "mode": "cash"}
    )
    collect = await confirm_ok(owner, collect_draft)
    payout = await confirm_ok(
        owner,
        await draft_ok(
            owner, "/api/payouts/drafts", {"farmer_id": ramesh["id"], "amount_paise": "50000", "mode": "upi"}
        ),
    )
    advance = await confirm_ok(
        owner,
        await draft_ok(
            owner, "/api/advances/drafts", {"farmer_id": kishan["id"], "amount_paise": "100000", "mode": "cash"}
        ),
    )
    cost = await confirm_ok(
        owner,
        await draft_ok(
            owner, "/api/cost-payments/drafts", {"category": "labour", "amount_paise": "15000", "mode": "cash"}
        ),
    )
    r = await owner.post(f"/api/lots/{lot2['id']}/returns/drafts", {"quantity": "10", "reason": "Unsold, taken back"})
    assert r.status_code == 201, r.text
    ret = await confirm_ok(owner, r.json())
    r = await owner.post(f"/api/lots/{lot2['id']}/close/drafts", {})
    assert r.status_code == 201, r.text
    close = await confirm_ok(owner, r.json())
    return {
        "parties": {"ramesh": ramesh, "kishan": kishan, "salim": salim, "pappu": pappu, "gupta": gupta},
        "lot": lot,
        "lot2": lot2,
        "sales": (s1, s2, s3),
        "settle": settle,
        "collect": collect,
        "collect_draft": collect_draft,
        "payout": payout,
        "advance": advance,
        "cost": cost,
        "return": ret,
        "close": close,
    }


EXPECTED_ORDER = [
    ("lot", "lot_close"),
    ("lot", "lot_return"),
    ("money", "cost_payment"),
    ("money", "advance"),
    ("money", "payout"),
    ("money", "collection"),
    ("money", "settlement"),
    ("sale", "full_settlement"),
    ("sale", "full_settlement"),
    ("money", "collection"),
    ("sale", "full_settlement"),
    ("arrival", "lot_intake"),
    ("money", "advance"),
    ("arrival", "lot_intake"),
]


async def test_activity_golden_day(owner: ApiClient) -> None:
    g = await _golden_day(owner)
    p = g["parties"]
    before = _counts()
    feed = await _feed(owner)
    assert _counts() == before, "reading the feed must not create records"
    assert feed["date"] == today_kolkata().isoformat() and feed["kind"] is None and feed["excludes_drafts"] is True
    assert feed["day_status"] == "open"
    items = feed["items"]
    assert {i["subtype"]: i["direction"] for i in items if i["kind"] == "money"} == {
        "collection": "in",
        "payout": "out",
        "advance": "out",
        "cost_payment": "out",
        "settlement": None,
    }
    assert all(i["direction"] is None for i in items if i["kind"] != "money")
    assert [(i["kind"], i["subtype"]) for i in items] == EXPECTED_ORDER
    assert feed["next_cursor"] is None
    stamps = [i["occurred_at"] for i in items]
    assert stamps == sorted(stamps, reverse=True) and all(s.endswith("Z") for s in stamps)
    assert all(i["business_date"] == feed["date"] and not i["reversed"] for i in items)

    by = {(i["kind"], i["subtype"], i["id"]): i for i in items}
    arrivals = [i for i in items if i["kind"] == "arrival"]
    first = arrivals[-1]
    assert first["parties"] == [
        {"id": p["ramesh"]["id"], "short_ref": p["ramesh"]["short_ref"], "name": "Ramesh", "role": "farmer"}
    ]
    assert first["quantity"] == "40" and first["unit"] == "crate" and first["amount_paise"] is None
    assert first["lot"] == {
        "id": g["lot"]["id"],
        "short_ref": g["lot"]["short_ref"],
        "crop": "Tomato",
        "quantity": "40",
        "unit": "crate",
    }
    assert first["short_ref"].startswith("R-") and first["draft_id"] and first["receipt_id"]

    sales = [i for i in items if i["kind"] == "sale"][::-1]
    assert [(s["quantity"], s["rate"], s["amount_paise"], s["payment_mode"]) for s in sales] == [
        ("12", "340.00", "408000", "credit"),
        ("18", "330.00", "594000", "cash"),
        ("10", "320.00", "320000", "credit"),
    ]
    assert [s["detail"]["farmer_fee_paise"] for s in sales] == ["24500", "35600", "19200"]
    assert [s["parties"][1]["name"] for s in sales] == ["Salim", "Pappu", "Gupta"]
    assert [s["parties"][1]["role"] for s in sales] == ["buyer"] * 3
    for s, confirmed in zip(sales, g["sales"], strict=True):
        assert s["id"] == confirmed["receipt"]["result"]["sale"]["id"]
        assert s["short_ref"] == confirmed["receipt"]["short_ref"]
        assert s["draft_id"] == confirmed["draft"]["id"]

    cash_receipt = items[EXPECTED_ORDER.index(("money", "collection"), 6)]
    assert cash_receipt["detail"]["sale_id"] == sales[1]["id"]
    assert cash_receipt["event_id"] == sales[1]["event_id"]
    assert (cash_receipt["amount_paise"], cash_receipt["payment_mode"]) == ("594000", "cash")

    settlement = next(i for i in items if i["subtype"] == "settlement")
    det = settlement["detail"]
    assert (det["gross_paise"], det["farmer_fee_paise"], det["labour_paise"], det["recovery_paise"]) == (
        "1322000",
        "79300",
        "20000",
        "200000",
    )
    assert settlement["amount_paise"] == det["net_paise"] == "1022700"
    assert settlement["lot"]["id"] == g["lot"]["id"]

    collection = items[5]
    assert collection["amount_paise"] == "500000" and collection["payment_mode"] == "cash"
    assert collection["parties"][0]["name"] == "Salim" and collection["parties"][0]["role"] == "buyer"
    assert collection["detail"]["sale_id"] is None
    assert collection["short_ref"] == g["collect"]["receipt"]["short_ref"]
    payout = items[4]
    assert (payout["amount_paise"], payout["payment_mode"], payout["parties"][0]["name"]) == ("50000", "upi", "Ramesh")
    advance = items[3]
    assert (advance["amount_paise"], advance["parties"][0]["name"]) == ("100000", "Kishan")
    intake_adv = items[12]
    assert intake_adv["detail"] == {"source": "lot_intake"} and intake_adv["amount_paise"] == "50000"
    assert intake_adv["lot"]["id"] == g["lot2"]["id"]
    cost = items[2]
    assert (cost["amount_paise"], cost["detail"]["category"], cost["parties"]) == ("15000", "labour", [])
    ret, close = items[1], items[0]
    assert (ret["quantity"], ret["unit"], ret["lot"]["crop"]) == ("10", "crate", "Onion")
    assert close["lot"]["id"] == g["lot2"]["id"] and close["detail"]["disposition"]["returned"] == "10"
    assert len(by) == len(items)
    # Every money value is an integer-paise string; quantities are exact decimal strings.
    for i in items:
        assert i["amount_paise"] is None or (isinstance(i["amount_paise"], str) and i["amount_paise"].isdigit())
        assert i["source"] is None  # confirmed through the draft API, no linkable source message

    t = feed["totals"]
    summary = (await owner.get("/api/reports/day-summary")).json()
    full, fee = summary["sales"]["full_settlement"], summary["sales"]["fee_only"]

    def mode_sum(block: dict[str, str]) -> str:
        return str(sum(int(v) for v in block.values()))

    assert t == {
        "arrivals_count": 2,
        "arrival_quantity_by_unit": {"crate": "50"},
        "sales_count": int(full["count"]) + int(fee["count"]),
        "sales_value_paise": str(int(full["gross_paise"]) + int(fee["gross_paise"])),
        "fee_only_value_paise": fee["gross_paise"],
        "collected_paise": mode_sum(summary["collections_by_mode"]),
        "paid_out_paise": mode_sum(summary["payouts_by_mode"]),
        "advances_paise": mode_sum(summary["advances_by_mode"]),
        "intake_advances_paise": "50000",
        "costs_paise": mode_sum(summary["cost_payments_by_mode"]),
        "commission_paise": summary["commission_accrued_paise"],
        "party_credit_applied_paise": summary["party_credit_applied_paise"],
    }
    assert (t["sales_count"], t["sales_value_paise"], t["commission_paise"]) == (3, "1322000", "79300")
    assert (t["collected_paise"], t["paid_out_paise"], t["advances_paise"], t["costs_paise"]) == (
        "1094000",
        "50000",
        "100000",
        "15000",
    )


async def test_activity_kind_filter_and_pagination(owner: ApiClient) -> None:
    await _golden_day(owner)
    full = await _feed(owner)
    for kind in ("arrival", "sale", "money", "lot", "correction", "day"):
        f = await _feed(owner, kind=kind)
        assert f["kind"] == kind and f["totals"] == full["totals"]
        assert f["items"] == [i for i in full["items"] if i["kind"] == kind]
    assert len((await _feed(owner, kind="money"))["items"]) == 7

    seen: list[dict[str, Any]] = []
    cursor = None
    pages = 0
    while True:
        params: dict[str, Any] = {"limit": 4}
        if cursor:
            params["cursor"] = cursor
        page = await _feed(owner, **params)
        assert len(page["items"]) <= 4 and page["totals"] == full["totals"]
        seen += page["items"]
        pages += 1
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert pages == 4 and seen == full["items"]

    money = await _feed(owner, kind="money", limit=3)
    rest = await _feed(owner, kind="money", limit=200, cursor=money["next_cursor"])
    assert money["items"] + rest["items"] == [i for i in full["items"] if i["kind"] == "money"]
    assert rest["next_cursor"] is None

    yesterday = (today_kolkata() - timedelta(days=1)).isoformat()
    empty = await _feed(owner, date=yesterday)
    assert empty["items"] == [] and empty["totals"]["sales_count"] == 0 and empty["totals"]["arrivals_count"] == 0
    assert empty["day_status"] is None

    for params in ({"kind": "drafts"}, {"date": "29-11-2026"}, {"limit": "0"}, {"limit": "201"}, {"cursor": "x!"}):
        r = await owner.get(_url(owner), ws=False, params=params)
        assert r.status_code == 422, (params, r.text)


def _subtypes(feed: dict[str, Any]) -> list[str]:
    return [i["subtype"] for i in feed["items"]]


async def test_activity_lot_and_party_history(owner: ApiClient, client_factory: Any) -> None:
    g = await _golden_day(owner)
    p = g["parties"]
    full = (await _feed(owner))["items"]

    lot = await _feed(owner, lot_id=g["lot"]["id"])
    assert lot["date"] is None and lot["totals"] is None and lot["day_status"] is None
    assert lot["lot_id"] == g["lot"]["id"] and lot["party_id"] is None
    assert _subtypes(lot) == [
        "settlement",
        "full_settlement",
        "full_settlement",
        "collection",
        "full_settlement",
        "lot_intake",
    ]
    assert lot["items"] == [i for i in full if i["lot"] and i["lot"]["id"] == g["lot"]["id"]]
    lot2 = await _feed(owner, lot_id=g["lot2"]["id"])
    assert _subtypes(lot2) == ["lot_close", "lot_return", "lot_intake", "advance"]

    assert _subtypes(await _feed(owner, party_id=p["salim"]["id"])) == ["collection", "full_settlement"]
    assert _subtypes(await _feed(owner, party_id=p["pappu"]["id"])) == ["full_settlement", "collection"]
    assert _subtypes(await _feed(owner, party_id=p["ramesh"]["id"])) == [
        "payout",
        "settlement",
        "full_settlement",
        "full_settlement",
        "full_settlement",
        "lot_intake",
    ]
    kishan = await _feed(owner, party_id=p["kishan"]["id"])
    assert _subtypes(kishan) == ["lot_close", "lot_return", "advance", "lot_intake", "advance"]
    both = await _feed(owner, party_id=p["kishan"]["id"], lot_id=g["lot2"]["id"], kind="money")
    assert [(i["subtype"], i["amount_paise"]) for i in both["items"]] == [("advance", "50000")]

    # Keyset paging over a lot history returns the same records in the same order.
    seen: list[dict[str, Any]] = []
    cursor = None
    while True:
        params: dict[str, Any] = {"lot_id": g["lot"]["id"], "limit": 2}
        if cursor:
            params["cursor"] = cursor
        page = await _feed(owner, **params)
        seen += page["items"]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert seen == lot["items"]

    today = today_kolkata()
    assert _subtypes(await _feed(owner, lot_id=g["lot"]["id"], date=today.isoformat()))[0] == "settlement"
    dated = await _feed(owner, party_id=p["ramesh"]["id"], date=today.isoformat())
    assert dated["date"] == today.isoformat() and dated["totals"] is None and dated["day_status"] == "open"
    assert (await _feed(owner, lot_id=g["lot"]["id"], date=(today - timedelta(days=1)).isoformat()))["items"] == []
    assert (await _feed(owner, lot_id=g["lot"]["id"], kind="day"))["items"] == []

    assert (await owner.get(_url(owner), ws=False, params={"lot_id": str(uuid.uuid4())})).status_code == 404
    assert (await owner.get(_url(owner), ws=False, params={"party_id": str(uuid.uuid4())})).status_code == 404
    assert (await owner.get(_url(owner), ws=False, params={"lot_id": "L-0001"})).status_code == 422
    # Another business cannot use A's lot or party id against its own feed.
    other = client_factory(owner.app)
    await other.login("+919812349998")
    await other.create_workspace("Verma Fruits")
    assert (await other.get(_url(other), ws=False, params={"lot_id": g["lot"]["id"]})).status_code == 404
    assert (await other.get(_url(other), ws=False, params={"party_id": p["salim"]["id"]})).status_code == 404


async def test_activity_workspace_isolation(owner: ApiClient, client_factory: Any) -> None:
    await _golden_day(owner)
    other = client_factory(owner.app)
    await other.login("+919812349999")
    await other.create_workspace("Verma Fruits")
    await other.create_party("Bhola", ["farmer"])
    b = await _feed(other)
    assert b["items"] == [] and b["workspace_id"] == other.ws
    assert all(v in (0, "0", {}) for v in b["totals"].values()), b["totals"]
    # Workspace B's member cannot read A's feed by naming A in the path (or by header).
    r = await other.get(_url(other, owner.ws), ws=False)
    assert r.status_code in (403, 404)
    r = await other.get(_url(other, owner.ws), ws=owner.ws)
    assert r.status_code in (403, 404)
    # A's owner sees nothing of B, and B's records never leak into A.
    a = await _feed(owner)
    names = {pp["name"] for i in a["items"] for pp in i["parties"]}
    assert "Bhola" not in names
    assert (await owner.get(_url(owner, other.ws), ws=False)).status_code in (403, 404)
    assert (await owner.get(_url(owner, str(uuid.uuid4())), ws=False)).status_code in (403, 404)
    # Staff without view_reports cannot read the feed.
    staff = await add_staff(owner, client_factory, "+919812340188", "payments")
    assert (await staff.get(_url(owner), ws=False)).status_code == 403


async def test_activity_amendment_carry_day_close_and_source(owner: ApiClient, farmer: dict[str, Any]) -> None:
    buyer = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    lot = await owner.create_lot(farmer["id"], quantity="20")
    await sale(owner, lot["id"], buyer["id"], "5", "300", "credit")
    collect_draft = await draft_ok(
        owner, "/api/collections/drafts", {"party_id": buyer["id"], "amount_paise": "100000", "mode": "cash"}
    )
    collect = await confirm_ok(owner, collect_draft)

    # Synthetic fixture: a text source message that produced the collection draft.
    ws_id = owner.ws
    user_id = superuser_sql("SELECT actor_user_id::text FROM business_event LIMIT 1")[0][0]
    conv_id, msg_id = str(uuid.uuid4()), str(uuid.uuid4())
    superuser_sql(
        "INSERT INTO conversation (workspace_id, id, actor_user_id) VALUES (%s, %s, %s)", (ws_id, conv_id, user_id)
    )
    superuser_sql(
        "INSERT INTO source_message (workspace_id, id, conversation_id, actor_user_id, channel, kind, payload_hash, "
        "text_body, job_id, draft_ids, stage, state) VALUES (%s, %s, %s, %s, 'web', 'text', 'synthetic', "
        "'Salim ne 1000 diye', %s,ARRAY[%s]::uuid[], 'drafted', 'drafted')",
        (ws_id, msg_id, conv_id, user_id, str(uuid.uuid4()), collect_draft["id"]),
    )

    r = await owner.post(
        "/api/amendments/drafts",
        {"target_id": collect["receipt"]["business_event_id"], "action": "reverse", "reason": "entered twice"},
    )
    assert r.status_code == 201, r.text
    await confirm_ok(owner, r.json())
    carry = (await owner.post(f"/api/lots/{lot['id']}/carry/drafts", {})).json()
    await confirm_ok(owner, carry)
    draft = await close_draft(owner)
    assert draft["can_confirm"], draft["preview"]
    await confirm_ok(owner, draft)

    feed = await _feed(owner)
    kinds = [(i["kind"], i["subtype"]) for i in feed["items"]]
    assert kinds[:3] == [("day", "day_close"), ("lot", "lot_carry"), ("correction", "amendment")]
    assert feed["day_status"] == "closed"
    day, carry_item, amend = feed["items"][:3]
    assert day["detail"]["snapshot_hash"] and day["business_date"] == feed["date"]
    assert (
        carry_item["quantity"] == "15"
        and carry_item["detail"]["to_date"] == (today_kolkata() + timedelta(days=1)).isoformat()
    )
    assert amend["detail"]["original_kind"] == "collection" and amend["detail"]["action"] == "reverse"
    assert amend["detail"]["original_event_id"] == collect["receipt"]["business_event_id"]
    reversed_collection = next(i for i in feed["items"] if i["subtype"] == "collection")
    assert reversed_collection["reversed"] is True
    assert reversed_collection["source"] == "text" and reversed_collection["source_message_id"] == msg_id
    assert reversed_collection["source_channel"] == "web"

    summary = (await owner.get("/api/reports/day-summary")).json()
    assert feed["totals"]["collected_paise"] == "0" == str(sum(int(v) for v in summary["collections_by_mode"].values()))
    assert feed["totals"]["sales_count"] == 1 and feed["totals"]["sales_value_paise"] == "150000"
    assert [i["subtype"] for i in (await _feed(owner, kind="correction"))["items"]] == ["amendment"]
    assert [i["subtype"] for i in (await _feed(owner, kind="day"))["items"]] == ["day_close"]
    buyer_history = await _feed(owner, party_id=buyer["id"])
    assert _subtypes(buyer_history) == ["amendment", "collection", "full_settlement"]
    assert buyer_history["items"][1]["reversed"] is True
    lot_history = await _feed(owner, lot_id=lot["id"])
    assert _subtypes(lot_history) == ["lot_carry", "full_settlement", "lot_intake"]
