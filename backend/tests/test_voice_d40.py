# ruff: noqa: F811  (the `market` fixture is imported from test_voice_pipeline)
"""D40 voice-only intents with a FAKE model (labelled synthetic) over real PostgreSQL and the shared draft service."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest

from tests.conftest import ApiClient, superuser_sql
from tests.test_voice_pipeline import drain, fakes, market, send_text, status  # noqa: F401
from tests.voice_fakes import FakeInterpreter


@pytest.fixture(autouse=True)
def _manual_confirm(request: pytest.FixtureRequest) -> None:
    """These tests exercise draft cards; D41 auto-record has its own tests (test_voice_d41.py)."""
    if "app" in request.fixturenames:
        request.getfixturevalue("app").state.settings.voice_auto_record = False


USER_SENTENCE = (
    "आज 3 फार्मर्स आए हैं, रमेश, विघ्नेश और गणेश। रमेश का 40 क्रेट टोमेटो है और विघ्नेश का 20 क्रेट टोमेटो है और "
    "गणेश का 50 क्रेट्स टोमेटो है। ये रजिस्टर करो।"
)


async def three_farmers(turn: Any, tools: Any) -> str:
    for name in ("Ramesh", "Vighnesh", "Ganesh"):
        await tools.propose_party(name, "farmer")
    for name, qty in (("Ramesh", "40"), ("Vighnesh", "20"), ("Ganesh", "50")):
        await tools.propose_arrival(farmer_query=name, crop="टोमेटो", quantity=qty, unit="crates")
    return "Sab register ho gaya!"


def script_of(*calls: tuple[str, dict[str, Any]]) -> Any:
    async def script(turn: Any, tools: Any) -> str:
        for name, kwargs in calls:
            await getattr(tools, name)(**kwargs)
        return "ho gaya"

    return script


async def run(owner: ApiClient, app: Any, text: str, crid: str, script: Any) -> dict[str, Any]:
    receipt = await send_text(owner, text, crid)
    await drain(app, fakes(interpreter=FakeInterpreter(script)))
    return await status(owner, receipt)


async def test_users_three_farmers_sentence(owner: ApiClient, app: Any, farmer: dict) -> None:
    receipt = await send_text(owner, USER_SENTENCE, "req-d40-farmers1")
    await drain(app, fakes(interpreter=FakeInterpreter(three_farmers)))
    st = await status(owner, receipt)
    kinds = sorted(d["kind"] for d in st["drafts"])
    # Ramesh exists already: his arrival is drafted now; the two new farmers get party drafts and parked arrivals
    assert kinds == ["lot_intake", "party_create", "party_create"], st
    assert st["stage"] == "clarification"  # the workspace requires a transport amount on each lot
    assert st["reply"].count("Transport charge for Ramesh, Vighnesh, Ganesh lots? (₹ each, or say 0)") == 1
    assert "Ramesh already exists" in st["reply"] and st["clarification"]["missing_fields"] == ["transport_paise"]
    assert len(st["parked"]) == 2 and all(x["waiting_for_draft_id"] for x in st["parked"])
    assert "ho gaya" not in st["reply"].lower()
    arrival = next(d for d in st["drafts"] if d["kind"] == "lot_intake")
    lot = (await owner.get(f"/api/drafts/{arrival['id']}")).json()
    assert (lot["payload"]["farmer_id"], lot["payload"]["crop"], lot["payload"]["quantity"]) == (
        farmer["id"],
        "Tomato",
        "40",
    )
    assert lot["status"] == "blocked" and lot["preview"]["missing_fields"] == ["transport_paise"]
    assert superuser_sql("SELECT draft_kind, party_role, state FROM voice_pending_sale ORDER BY created_at") == [
        ("lot_intake", "farmer", "waiting"),
        ("lot_intake", "farmer", "waiting"),
    ]
    # confirm Vighnesh: his 20-crate arrival appears automatically
    parties = [d for d in st["drafts"] if d["kind"] == "party_create"]
    vig = next(
        p
        for p in [(await owner.get(f"/api/drafts/{d['id']}")).json() for d in parties]
        if p["payload"]["display_name"] == "Vighnesh"
    )
    r = await owner.confirm(vig)
    assert r.status_code == 200, r.text
    await drain(app, fakes())
    st = await status(owner, receipt)
    lots = [(await owner.get(f"/api/drafts/{d['id']}")).json() for d in st["drafts"] if d["kind"] == "lot_intake"]
    assert sorted(x["payload"]["quantity"] for x in lots) == ["20", "40"]
    new = next(x for x in lots if x["payload"]["quantity"] == "20")
    assert new["payload"]["farmer_id"] == r.json()["receipt"]["result"]["party"]["id"] and new["receipt"] is None
    assert len(st["parked"]) == 1 and new["id"] in [d["id"] for d in st["drafts"]]
    assert superuser_sql("SELECT state FROM voice_pending_sale ORDER BY created_at") in (
        [("drafted",), ("waiting",)],
        [("waiting",), ("drafted",)],
    )


async def test_arrival_with_transport_is_ready(owner: ApiClient, app: Any, farmer: dict) -> None:
    st = await run(
        owner,
        app,
        "Ramesh 40 crate tamatar, bhada 0",
        "req-d40-arr-1",
        script_of(
            (
                "propose_arrival",
                {
                    "farmer_query": "Ramesh",
                    "crop": "tamatar",
                    "quantity": "40",
                    "unit": "crate",
                    "transport_rupees": "0",
                },
            )
        ),
    )
    assert st["stage"] == "drafted" and [d["kind"] for d in st["drafts"]] == ["lot_intake"]
    assert st["drafts"][0]["status"] == "awaiting_confirmation"
    assert st["reply"].startswith("Draft ready (not saved yet): Arrival 40 crate Tomato from Ramesh")


async def test_money_and_lot_intents_create_drafts(owner: ApiClient, app: Any, market: dict) -> None:
    calls = (
        ("propose_collection", {"buyer_query": "Salim", "amount_rupees": "500", "mode": "upi"}),
        ("propose_advance", {"farmer_query": "Ramesh", "amount_rupees": "1000", "mode": "cash"}),
        ("propose_cost_payment", {"category": "hamali", "amount_rupees": "200", "mode": "cash"}),
        (
            "propose_additional_arrival",
            {"farmer_query": "Ramesh", "crop": "tamatar", "quantity": "5", "transport_rupees": "0"},
        ),
        ("propose_carry", {"farmer_query": "Ramesh", "crop": "tamatar"}),
        ("propose_opening_balance", {"party_query": "Salim", "role": "buyer", "amount_rupees": "6500"}),
    )
    st = await run(owner, app, "kai entries", "req-d40-money1", script_of(*calls))
    kinds = sorted(d["kind"] for d in st["drafts"])
    assert kinds == sorted(["collection", "advance", "cost_payment", "lot_arrival", "lot_carry", "opening_balance"]), st
    assert superuser_sql(
        "SELECT count(*) FROM confirmation_receipt WHERE kind IN "
        "('collection','advance','cost_payment','lot_arrival','lot_carry','opening_balance')"
    ) == [(0,)]


async def test_missing_amount_asks_only_for_it(owner: ApiClient, app: Any, market: dict) -> None:
    st = await run(
        owner,
        app,
        "Salim ne paise diye",
        "req-d40-miss1",
        script_of(("propose_collection", {"buyer_query": "Salim", "mode": "cash"})),
    )
    assert st["stage"] == "clarification" and st["clarification"]["missing_fields"] == ["amount"]
    assert st["drafts"] == []


async def test_sales_munim_cannot_settle_and_non_owner_cannot_close_day(
    owner: ApiClient, app: Any, market: dict, client_factory: Any
) -> None:
    r = await owner.post("/api/invites", {"phone": "+919811111111", "role_preset": "sales"}, ws=False)
    if r.status_code == 422:
        r = await owner.post("/api/invites", {"phone": "+919811111111", "role_preset": "sales"})
    assert r.status_code == 201, r.text
    munim = client_factory()
    await munim.login("+919811111111")
    assert (await munim.post(f"/api/invites/{r.json()['token']}/accept", {}, ws=False)).status_code == 200
    munim.ws = owner.ws
    st = await run(
        munim,
        app,
        "Ramesh ka lot settle karo, aur din band karo",
        "req-d40-perm1",
        script_of(
            ("propose_settlement", {"farmer_query": "Ramesh", "crop": "tamatar", "subject": "lot"}),
            ("request_day_close", {}),
        ),
    )
    assert st["stage"] == "clarification" and st["drafts"] == []
    assert "permission" in st["reply"] and "Only the owner can close the day" in st["reply"]
    own = await run(owner, app, "aaj ka hisaab band karo", "req-d40-close1", script_of(("request_day_close", {})))
    assert [d["kind"] for d in own["drafts"]] == ["day_close"]


async def test_queries_answer_with_server_text(owner: ApiClient, app: Any, market: dict) -> None:
    st = await run(
        owner,
        app,
        "kitna maal bacha hai, Salim ka kitna baaki",
        "req-d40-query1",
        script_of(
            ("query_stock", {}), ("query_balance", {"party_query": "Salim", "role": "buyer"}), ("query_today_sales", {})
        ),
    )
    assert st["stage"] == "answered" and st["drafts"] == []
    assert f"{market['lot']['short_ref']} Ramesh Tomato: 40 crate" in st["reply"]
    assert "Salim" in st["reply"] and "nothing outstanding" in st["reply"]
    assert "Today's confirmed sales: 0" in st["reply"] and "ho gaya" not in st["reply"]


async def test_statement_issue_has_no_economic_effect(owner: ApiClient, app: Any, market: dict) -> None:
    before = superuser_sql("SELECT count(*) FROM journal")
    st = await run(
        owner,
        app,
        "Ramesh ki patti banao",
        "req-d40-stmt1",
        script_of(
            (
                "issue_statement",
                {"document": "lot_patti", "farmer_query": "Ramesh", "crop": "tamatar", "language": "hi"},
            )
        ),
    )
    assert st["stage"] == "answered" and "Lot patti ready:" in st["reply"] and "No money was posted" in st["reply"]
    assert superuser_sql("SELECT count(*) FROM journal") == before
    assert superuser_sql("SELECT count(*) FROM document") == [(1,)]


async def test_ten_instruction_cap_applies_to_all_intents(owner: ApiClient, app: Any, market: dict) -> None:
    calls = tuple(
        ("propose_collection", {"buyer_query": "Salim", "amount_rupees": str(10 + n), "mode": "cash"})
        for n in range(11)
    )
    st = await run(owner, app, "gyarah collections", "req-d40-cap01", script_of(*calls))
    # D42 runs entries one by one; after 10 the rest are refused and the user is asked to send them separately
    assert st["stage"] == "clarification" and "At most 10 entries per note" in st["reply"]
    assert len(st["drafts"]) == 10


def transport_answer(**kwargs: Any) -> Any:
    return script_of(("answer_transport", kwargs))


async def test_one_transport_answer_patches_all_blocked_and_parked_lots(
    owner: ApiClient, app: Any, farmer: dict
) -> None:
    first = await send_text(owner, USER_SENTENCE, "req-d40-trans-1")
    await drain(app, fakes(interpreter=FakeInterpreter(three_farmers)))
    st = await status(owner, first)
    lot_id = next(d["id"] for d in st["drafts"] if d["kind"] == "lot_intake")
    st2 = await run(owner, app, "sab ka 0", "req-d40-trans-2", transport_answer(all_rupees="0"))
    assert st2["stage"] == "drafted", st2
    lot = (await owner.get(f"/api/drafts/{lot_id}")).json()
    assert (
        lot["status"] == "awaiting_confirmation" and lot["payload"]["transport_paise"] == "0" and lot["revision"] == 2
    )
    assert "waiting for a new farmer" in st2["reply"]
    # the parked arrivals carry the answer: confirming a farmer resumes a ready (not blocked) lot draft
    party = next(d for d in st["drafts"] if d["kind"] == "party_create")
    pd = (await owner.get(f"/api/drafts/{party['id']}")).json()
    assert (await owner.confirm(pd)).status_code == 200
    await drain(app, fakes())
    st = await status(owner, first)
    resumed = [(await owner.get(f"/api/drafts/{d['id']}")).json() for d in st["drafts"] if d["kind"] == "lot_intake"]
    new = next(x for x in resumed if x["id"] != lot_id)
    assert new["status"] == "awaiting_confirmation" and new["payload"]["transport_paise"] == "0"


async def test_per_farmer_transport_answer(owner: ApiClient, app: Any, farmer: dict) -> None:
    await owner.create_party("Mohan", ["farmer"], locality="X")

    async def two_lots(turn: Any, tools: Any) -> str:
        await tools.propose_arrival(farmer_query="Ramesh", crop="tamatar", quantity="10", unit="crate")
        await tools.propose_arrival(farmer_query="Mohan", crop="tamatar", quantity="5", unit="crate")
        return "x"

    st = await run(owner, app, "Ramesh 10, Mohan 5 crate tamatar", "req-d40-trans-3", two_lots)
    assert st["reply"].count("Transport charge for Ramesh, Mohan lots?") == 1

    async def answer(turn: Any, tools: Any) -> str:
        await tools.answer_transport(farmer_query="Ramesh", farmer_rupees="300")
        await tools.answer_transport(others_rupees="0")
        return "x"

    await run(owner, app, "Ramesh 300 baaki 0", "req-d40-trans-4", answer)
    lots = {}
    for d in st["drafts"]:
        x = (await owner.get(f"/api/drafts/{d['id']}")).json()
        lots[x["preview"]["farmer"]["display_name"]] = x["payload"]["transport_paise"]
    assert lots == {"Ramesh": "30000", "Mohan": "0"}


async def test_party_merge_by_voice_owner_only_with_impact(
    owner: ApiClient, app: Any, farmer: dict, client_factory: Any
) -> None:
    dup = await owner.create_party("Ramesh Kumar", ["farmer"], locality="Baldi")
    merge = script_of(
        ("propose_party_merge", {"keep_query": "Ramesh", "duplicate_query": "Ramesh Kumar", "role": "farmer"})
    )
    st = await run(owner, app, "Ramesh aur Ramesh Kumar ek hi hain, merge karo", "req-d40-merge1", merge)
    assert [d["kind"] for d in st["drafts"]] == ["party_merge"], st
    draft = (await owner.get(f"/api/drafts/{st['drafts'][0]['id']}")).json()
    assert draft["payload"]["source_party_id"] == dup["id"] and draft["payload"]["target_party_id"] == farmer["id"]
    assert "impact" in draft["preview"] or "open_drafts" in str(draft["preview"])
    r = await owner.post("/api/invites", {"phone": "+919822222222", "role_preset": "payments"})
    munim = client_factory()
    await munim.login("+919822222222")
    assert (await munim.post(f"/api/invites/{r.json()['token']}/accept", {}, ws=False)).status_code == 200
    munim.ws = owner.ws
    st = await run(munim, app, "merge karo", "req-d40-merge2", merge)
    assert st["drafts"] == [] and "permission" in st["reply"]


async def test_party_merge_ambiguous_target_asks(owner: ApiClient, app: Any, farmer: dict) -> None:
    await owner.create_party("Ramesh", ["farmer"], locality="Other village")
    st = await run(
        owner,
        app,
        "Ramesh ko merge karo",
        "req-d40-merge3",
        script_of(("propose_party_merge", {"keep_query": "Ramesh", "duplicate_query": "Ramesh", "role": "farmer"})),
    )
    assert st["stage"] == "clarification" and st["drafts"] == []
    assert "Which one do you mean?" in st["reply"]


async def test_correction_of_saved_sale_by_voice(owner: ApiClient, app: Any, market: dict) -> None:
    from tests.voice_fakes import GOLDEN_TEXT, golden_script

    sale = await run(owner, app, GOLDEN_TEXT, "req-d40-corr-1", golden_script)
    draft = (await owner.get(f"/api/drafts/{sale['drafts'][0]['id']}")).json()
    receipt = (await owner.confirm(draft)).json()["receipt"]
    fix = script_of(
        (
            "propose_correction",
            {"record": "sale", "party_query": "Ramesh", "day": "aaj", "quantity": "14", "rate_rupees": "340"},
        )
    )
    st = await run(owner, app, "Ramesh wali sale 12 nahi 14 crate thi", "req-d40-corr-2", fix)
    assert [d["kind"] for d in st["drafts"]] == ["amendment"], st
    amend = (await owner.get(f"/api/drafts/{st['drafts'][0]['id']}")).json()
    assert amend["payload"]["target_id"] == receipt["id"] and amend["payload"]["action"] == "replace"
    assert amend["payload"]["replacement"]["quantity"] == "14"
    assert superuser_sql("SELECT count(*) FROM business_event WHERE kind = 'amendment'") == [(0,)]


async def test_correction_with_two_candidate_records_asks(owner: ApiClient, app: Any, market: dict) -> None:
    from tests.voice_fakes import GOLDEN_TEXT, golden_script

    for i, text in enumerate((GOLDEN_TEXT, GOLDEN_TEXT + " dusri")):
        sale = await run(owner, app, text, f"req-d40-corr-a{i}", golden_script)
        draft = (await owner.get(f"/api/drafts/{sale['drafts'][0]['id']}")).json()
        assert (await owner.confirm(draft)).status_code == 200
    st = await run(
        owner,
        app,
        "Ramesh wali sale theek karo",
        "req-d40-corr-b",
        script_of(("propose_correction", {"record": "sale", "party_query": "Ramesh", "quantity": "10"})),
    )
    assert st["stage"] == "clarification" and st["drafts"] == []
    assert st["clarification"]["missing_fields"] == ["record"] and len(st["clarification"]["candidates"]["record"]) == 2


async def test_day_close_note_does_not_block_itself_but_other_inflight_messages_do(
    owner: ApiClient, app: Any, market: dict
) -> None:
    close = script_of(("request_day_close", {}))
    st = await run(owner, app, "aaj ka din band karo", "req-d40-dc-01", close)
    draft = (await owner.get(f"/api/drafts/{st['drafts'][0]['id']}")).json()
    assert draft["kind"] == "day_close" and "still being processed" not in str(draft["preview"]), draft["preview"]
    # a different note still in flight keeps blocking the close
    other = await send_text(owner, "kuch aur", "req-d40-dc-02")
    superuser_sql("UPDATE job SET next_attempt_at = now() + interval '1 hour' WHERE id = %s", (other["job_id"],))
    st = await run(owner, app, "din band karo phir se", "req-d40-dc-03", close)
    draft = (await owner.get(f"/api/drafts/{st['drafts'][0]['id']}")).json()
    assert "1 message(s) are still being processed" in str(draft["preview"]) and draft["status"] == "blocked"
    assert "Some notes are still being processed; try again in a moment." in st["reply"]
    assert "pending_sources" not in st["reply"]


async def test_patti_on_unsettled_lot_settles_first_then_issues(owner: ApiClient, app: Any, market: dict) -> None:
    from tests.voice_fakes import GOLDEN_TEXT, golden_script

    sale = await run(owner, app, GOLDEN_TEXT, "req-d40-patti-1", golden_script)
    assert (await owner.confirm((await owner.get(f"/api/drafts/{sale['drafts'][0]['id']}")).json())).status_code == 200
    patti = script_of(("issue_statement", {"document": "lot_patti", "farmer_query": "Ramesh", "crop": "tamatar"}))
    receipt = await send_text(owner, "Ramesh ki patti banao", "req-d40-patti-2")
    await drain(app, fakes(interpreter=FakeInterpreter(patti)))
    st = await status(owner, receipt)
    assert [d["kind"] for d in st["drafts"]] == ["settlement"], st
    assert "patti will be issued automatically after you confirm the settlement" in st["reply"]
    assert superuser_sql("SELECT count(*) FROM document") == [(0,)]
    settlement = (await owner.get(f"/api/drafts/{st['drafts'][0]['id']}")).json()
    assert (await owner.confirm(settlement)).status_code == 200
    await drain(app, fakes())
    st = await status(owner, receipt)
    assert len(st["documents"]) == 1 and st["documents"][0]["type"] == "lot_patti"
    events = (await owner.get(f"/api/conversations/{receipt['conversation_id']}/events")).json()["items"]
    assert any("Settlement confirmed. Lot patti ready" in str(e["body"]) for e in events)
    journals = superuser_sql("SELECT count(*) FROM journal")
    again = await run(owner, app, "Ramesh ki patti dobara do", "req-d40-patti-3", patti)
    assert again["stage"] == "answered" and "Lot patti ready" in again["reply"] and again["drafts"] == []
    assert superuser_sql("SELECT count(*) FROM journal") == journals


CORRECTION_SENTENCE = "विघ्नेश वाले टमाटर की सुरेश ट्रेडर्स वाली बिक्री 10 नहीं 8 क्रेट थी, इसे ठीक करो"


async def _saved_sale(owner: ApiClient, lot_id: str, buyer_id: str, qty: str) -> dict:
    r = await owner.post(
        "/api/sales/drafts",
        {"lot_id": lot_id, "buyer_id": buyer_id, "quantity": qty, "rate_rupees": "300", "payment_mode": "credit"},
    )
    assert r.status_code == 201, r.text
    r = await owner.confirm(r.json())
    assert r.status_code == 200, r.text
    return r.json()["receipt"]


async def test_patch_without_open_draft_falls_back_to_correction(owner: ApiClient, app: Any, market: dict) -> None:
    vig = await owner.create_party("Vighnesh", ["farmer"], locality="Narela")
    suresh = await owner.create_party("Suresh Traders", ["buyer"], locality="Azadpur")
    vig_lot = await owner.create_lot(vig["id"])
    target = await _saved_sale(owner, vig_lot["id"], suresh["id"], "10")
    await _saved_sale(owner, market["lot"]["id"], market["buyer"]["id"], "10")  # another sale of 10 crates
    st = await run(owner, app, CORRECTION_SENTENCE, "req-d40-corr-hi", script_of(("patch_draft", {"quantity": "8"})))
    assert [d["kind"] for d in st["drafts"]] == ["amendment"], st
    amend = (await owner.get(f"/api/drafts/{st['drafts'][0]['id']}")).json()
    assert amend["payload"]["target_id"] == target["id"]
    assert amend["payload"]["action"] == "replace" and amend["payload"]["replacement"] == {"quantity": "8"}
    assert "There is no open draft" not in st["reply"]


def test_every_scope_tool_is_registered_with_the_model() -> None:
    import inspect
    import re

    from app.voice import agent

    src = inspect.getsource(agent.build_tools)
    defined = set(re.findall(r"^    async def (\w+)\(", src, re.M)) | set(re.findall(r"^    def (\w+)\(", src, re.M))
    tail = src.split("    return [", 1)[1]
    registered = set(re.findall(r"^\s+(\w+),\s*$", tail, re.M))
    assert defined, "no tools found in build_tools"
    assert defined <= registered, f"tools defined but not given to the model: {sorted(defined - registered)}"


async def test_today_sales_answer_matches_day_report_after_amendment(owner: ApiClient, app: Any, market: dict) -> None:
    from app.context import workspace_transaction
    from app.domain.accounting import day_summary
    from app.domain.values import today_kolkata
    from tests.test_voice_pipeline import actor_for

    first = await _saved_sale(owner, market["lot"]["id"], market["buyer"]["id"], "10")
    await _saved_sale(owner, market["lot"]["id"], market["buyer"]["id"], "5")
    r = await owner.post(
        "/api/amendments/drafts",
        {"target_id": first["id"], "action": "replace", "replacement": {"quantity": "8"}, "reason": "Weighed again"},
    )
    assert r.status_code == 201, r.text
    amend = r.json()
    assert (await owner.confirm(amend)).status_code == 200
    st = await run(owner, app, "aaj ki bikri batao", "req-d40-today-2", script_of(("query_today_sales", {})))
    async with workspace_transaction(app.state.engine, await actor_for(owner), UUID(owner.ws)) as (conn, _):
        report = await day_summary(conn, today_kolkata())

    def grosses(node: Any) -> list[tuple[int, int]]:
        out: list[tuple[int, int]] = []
        if isinstance(node, dict):
            if "gross_paise" in node and "count" in node:
                out.append((int(node["count"]), int(node["gross_paise"])))
            for v in node.values():
                out += grosses(v)
        return out

    count = sum(c for c, _ in grosses(report))
    gross = sum(g for _, g in grosses(report))
    assert (count, gross) == (2, (8 + 5) * 300 * 100)
    from app.domain.draft_kinds import rupees

    assert st["reply"] == f"Today's confirmed sales: {count}, total {rupees(gross)}."


async def test_repeated_party_proposals_in_one_note_make_one_party_draft(owner: ApiClient, app: Any) -> None:
    st = await run(
        owner,
        app,
        "Vighnesh naya farmer",
        "req-d40-dupparty",
        script_of(
            ("propose_party", {"display_name": "Vighnesh", "role": "farmer"}),
            ("propose_party", {"display_name": "विघ्नेश", "role": "farmer"}),
            ("propose_party", {"display_name": "Vignesh", "role": "farmer"}),
        ),
    )
    assert [d["kind"] for d in st["drafts"]] == ["party_create"], st


async def _dup_arrivals(turn: Any, tools: Any) -> str:
    await tools.propose_party("Vighnesh", "farmer")
    for name in ("Ramesh", "Ramesh", "Vighnesh", "विघ्नेश"):
        await tools.propose_arrival(
            farmer_query=name, crop="tamatar", quantity="40", unit="crate", transport_rupees="0"
        )
    return "x"


async def test_identical_proposals_in_one_turn_collapse_to_one(owner: ApiClient, app: Any, farmer: dict) -> None:
    st = await run(owner, app, "Ramesh aur Vighnesh ka 40 crate tamatar", "req-d40-dup-arr", _dup_arrivals)
    kinds = sorted(d["kind"] for d in st["drafts"])
    assert kinds == ["lot_intake", "party_create"], st
    assert superuser_sql("SELECT count(*) FROM voice_pending_sale") == [(1,)]
    assert len(st["parked"]) == 1
    assert st["reply"].count("Arrival 40 crate Tomato from Ramesh") == 1
    assert st["reply"].count("Arrival 40 crate Tomato from Vighnesh") == 1


async def test_explicit_repeat_words_keep_two_deliveries(owner: ApiClient, app: Any, farmer: dict) -> None:
    async def twice(turn: Any, tools: Any) -> str:
        for _ in range(2):
            await tools.propose_arrival(
                farmer_query="Ramesh", crop="tamatar", quantity="40", unit="crate", transport_rupees="0"
            )
        return "x"

    st = await run(owner, app, "Ramesh ka 40 crate tamatar do baar aaya", "req-d40-dup-two", twice)
    assert [d["kind"] for d in st["drafts"]] == ["lot_intake", "lot_intake"], st


LOST_SALE_SENTENCE = "रमेश वाले टमाटर में से 20 क्रेट सुरेश ट्रेडर्स को 500 रुपये क्रेट उधार"
HAMALI_SENTENCE = "रमेश के लॉट पर 200 रुपये हमाली दी, नकद"


def _party_only(follow_nudge: bool) -> Any:
    async def script(turn: Any, tools: Any) -> str:
        if turn.text.startswith("[server check]"):
            if follow_nudge:
                await tools.propose_sale(
                    farmer_query="Ramesh",
                    crop="tamatar",
                    buyer_query="Suresh Traders",
                    quantity="20",
                    unit="crate",
                    rate_rupees="500",
                    payment_mode="udhaar",
                )
            return "ok"
        await tools.propose_party("Suresh Traders", "buyer")
        return "ok"

    return script


async def test_new_buyer_without_sale_gets_one_nudge_and_parks_the_sale(
    owner: ApiClient, app: Any, market: dict
) -> None:
    interp = FakeInterpreter(_party_only(follow_nudge=True))
    receipt = await send_text(owner, LOST_SALE_SENTENCE, "req-d40-lost-1")
    await drain(app, fakes(interpreter=interp))
    st = await status(owner, receipt)
    assert len(interp.turns) == 2 and interp.turns[1].text.startswith("[server check] You registered buyer Suresh")
    assert [d["kind"] for d in st["drafts"]] == ["party_create"], st
    assert superuser_sql("SELECT draft_kind, party_field FROM voice_pending_sale") == [("sale", "buyer_id")]
    assert "sale will be drafted automatically" in st["reply"]


async def test_new_buyer_sale_never_lost_silently(owner: ApiClient, app: Any, market: dict) -> None:
    interp = FakeInterpreter(_party_only(follow_nudge=False))
    receipt = await send_text(owner, LOST_SALE_SENTENCE, "req-d40-lost-2")
    await drain(app, fakes(interpreter=interp))
    st = await status(owner, receipt)
    assert len(interp.turns) == 2
    assert "Buyer Suresh Traders is ready. The sale wasn't understood" in st["reply"]


async def test_hamali_misread_as_arrival_is_rerouted_to_cost_payment(owner: ApiClient, app: Any, market: dict) -> None:
    interp = FakeInterpreter(
        script_of(
            (
                "propose_arrival",
                {
                    "farmer_query": "Ramesh",
                    "advance_kind": "new_cash",
                    "advance_amount_rupees": "200",
                    "labour_rupees": "200",
                },
            )
        )
    )
    receipt = await send_text(owner, HAMALI_SENTENCE, "req-d40-hamali")
    await drain(app, fakes(interpreter=interp))
    st = await status(owner, receipt)
    assert [d["kind"] for d in st["drafts"]] == ["cost_payment"], st
    draft = (await owner.get(f"/api/drafts/{st['drafts'][0]['id']}")).json()
    assert (draft["payload"]["category"], draft["payload"]["amount_paise"], draft["payload"]["mode"]) == (
        "labour",
        "20000",
        "cash",
    )
    assert len(interp.turns) == 1
