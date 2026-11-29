# ruff: noqa: F811  (the `market` fixture is imported from test_voice_pipeline)
"""D42 agentic turn: business snapshot, sequential tools that return real recorded results, model-written reply
under a grounding validator, exact calculator. FAKE model (labelled synthetic), real PostgreSQL."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest

from app.voice.replies import allowed_numbers, numbers_in, validate_reply
from app.voice.tools import safe_calculate
from tests.conftest import CHARGES, ApiClient, superuser_sql
from tests.test_voice_pipeline import actor_for, drain, fakes, market, send_text, status  # noqa: F401
from tests.voice_fakes import FakeInterpreter

FARHAN_NOTE = (
    "ओ रमेश का पूरा क्रेट्स सेल हो गया, ओ कितना? ओ 40 का, 40 क्रेट्स सेल हो गया। फरहान को एक क्रेट के लिए 400 रुपये, ओ "
    "फरहान को ओ मेरे को पट्टी करके दे दो। फार्मर कोली के लिए कितना देना है? मैं फरहान को बोलता हूँ।"
)


@pytest.fixture(autouse=True)
def _auto(app: Any) -> None:
    app.state.settings.voice_auto_record = True


def test_calculate_is_exact_and_rounds_half_up() -> None:
    assert safe_calculate("40*400") == "16000.00"
    assert safe_calculate("16000*6%") == "960.00"
    assert safe_calculate("16000 - 960 - 200") == "14840.00"
    assert safe_calculate("0.125*1") == "0.13" and safe_calculate("10/3") == "3.33"
    for bad in ("__import__('os')", "2**8", "a+1", ""):
        with pytest.raises(ValueError):
            safe_calculate(bad)


def test_grounding_validator() -> None:
    results = [{"amounts": {"net": "₹14,840.00"}, "gross_paise": "1600000"}]
    allowed = allowed_numbers("Ramesh lot L-0001 available 40 crate", "40 क्रेट 400 रुपये", results)
    assert {"14840", "16000", "40", "400"} <= allowed
    assert validate_reply("Ramesh ko ₹14,840 dena hai (L-0001).", allowed, committed=0) == []
    assert "numbers not found" in validate_reply("Ramesh ko ₹15,000 dena hai.", allowed, 0)[0]
    assert "minus sign" in validate_reply("Balance -₹200 hai.", allowed, 0)[0]
    assert any("claims something was recorded" in p for p in validate_reply("Sale record kar di.", allowed, 0))
    assert validate_reply("Sale record kar di.", allowed, committed=1) == []
    assert numbers_in("R-0007 on 2026-11-30 at 10:30, ₹1,20,000.50") == {"120000.50"}


async def test_snapshot_carries_context(owner: ApiClient, app: Any, market: dict) -> None:
    from app.voice.context import build_snapshot

    conv = (await send_text(owner, "hello", "req-d42-snap"))["conversation_id"]
    snap = await build_snapshot(app.state.engine, await actor_for(owner), UUID(owner.ws), UUID(conv))
    assert "PARTIES" in snap and "Salim" in snap and "Ramesh" in snap
    assert f"{market['lot']['short_ref']} Ramesh" in snap and "available 40 crate" in snap
    assert "Business date (Asia/Kolkata)" in snap and len(snap) < 22_500


async def farhan_agent(turn: Any, tools: Any) -> str:
    """Multi-step fake agent: each call uses the previous result, like the real model."""
    if turn.text.startswith("[server check]"):
        return "x"
    buyer = await tools.propose_party("Farhan", "buyer")
    assert buyer.get("recorded") is True and buyer["party"]["ref"].startswith("B-"), buyer
    sale = await tools.propose_sale(
        farmer_query="Ramesh",
        crop="tamatar",
        buyer_query="Farhan",
        quantity="all",
        unit="crate",
        rate_rupees="400",
        payment_mode="udhaar",
    )
    assert sale.get("recorded") is True and sale["quantity"] == "40", sale
    patti = await tools.issue_statement(document="lot_patti", farmer_query="Ramesh", crop="tamatar")
    assert patti.get("recorded") is True and patti["kind"] == "settlement", patti
    answer = await tools.answer_farmer_payable(farmer_query="Ramesh")
    return f"Farhan ko 40 crate bik gaye, receipt {sale['receipt_ref']}. {answer['answer']}"


async def test_farhan_note_runs_as_a_sequential_agent(client_factory: Any, app: Any) -> None:
    c = client_factory()
    await c.login("+919812340042")
    await c.create_workspace("Agent Traders", charges={**CHARGES, "transport": {"basis": "none"}})
    farmer = await c.create_party("Ramesh", ["farmer"], locality="Baldi")
    await c.create_lot(farmer["id"], transport_paise=None)
    interp = FakeInterpreter(farhan_agent, model_reply=True)
    receipt = await send_text(c, FARHAN_NOTE, "req-d42-farhan")
    await drain(app, fakes(interpreter=interp))
    st = await status(c, receipt)
    kinds = [r["kind"] for r in st["recorded"]]
    assert kinds == ["party_create", "sale", "settlement"], st
    order = superuser_sql(
        "SELECT kind FROM confirmation_receipt WHERE workspace_id = %s AND kind <> 'lot_intake' ORDER BY created_at",
        (c.ws,),
    )
    assert [k for (k,) in order] == ["party_create", "party_create", "sale", "settlement"][-len(order) :]
    assert st["reply"].startswith("Farhan ko 40 crate bik gaye") and "dena hai" in st["reply"]
    assert "-₹" not in st["reply"]
    assert len(interp.turns) == 1  # grounded reply accepted without a rewrite


async def test_ungrounded_model_reply_falls_back_to_server_text(owner: ApiClient, app: Any, market: dict) -> None:
    async def script(turn: Any, tools: Any) -> str:
        if not turn.text.startswith("[server check]"):
            await tools.propose_sale(
                farmer_query="Ramesh",
                crop="tamatar",
                buyer_query="Salim",
                quantity="12",
                unit="crate",
                rate_rupees="340",
                payment_mode="udhaar",
            )
        return "Ho gaya, total ₹99,999 hua."

    interp = FakeInterpreter(script, model_reply=True)
    receipt = await send_text(owner, "Ramesh 12 crate Salim 340 udhaar", "req-d42-ground")
    await drain(app, fakes(interpreter=interp))
    st = await status(owner, receipt)
    assert len(interp.turns) == 2 and interp.turns[1].text.startswith("[server check] Rewrite your last reply")
    assert "99,999" not in st["reply"] and st["reply"].startswith("Recorded: Sale 12 crate Tomato to Salim")


async def test_grounded_rewrite_is_used(owner: ApiClient, app: Any, market: dict) -> None:
    async def script(turn: Any, tools: Any) -> str:
        if turn.text.startswith("[server check]"):
            return "Salim ko 12 crate becha, ₹4,080.00."
        await tools.propose_sale(
            farmer_query="Ramesh",
            crop="tamatar",
            buyer_query="Salim",
            quantity="12",
            unit="crate",
            rate_rupees="340",
            payment_mode="udhaar",
        )
        return "Salim ko 12 crate becha, ₹4,500."

    receipt = await send_text(owner, "Ramesh 12 crate Salim 340 udhaar", "req-d42-rewrite")
    await drain(app, fakes(interpreter=FakeInterpreter(script, model_reply=True)))
    st = await status(owner, receipt)
    assert st["reply"] == "Salim ko 12 crate becha, ₹4,080.00." and len(st["recorded"]) == 1


async def test_calculate_tool_result_grounds_the_reply(owner: ApiClient, app: Any) -> None:
    async def script(turn: Any, tools: Any) -> str:
        out = await tools.calculate("40*400")
        return f"40 crate × ₹400 = ₹{out['result']}"

    receipt = await send_text(owner, "40 crate 400 ke hisaab se kitna", "req-d42-calc")
    await drain(app, fakes(interpreter=FakeInterpreter(script, model_reply=True)))
    st = await status(owner, receipt)
    assert st["reply"] == "40 crate × ₹400 = ₹16000.00" and st["recorded"] == []


async def test_hindi_question_without_records_is_a_clarification(owner: ApiClient, app: Any, market: dict) -> None:
    async def script(turn: Any, tools: Any) -> str:
        q = "रमेश के टमाटर की बिक्री के लिए मुझे प्रति क्रेट का रेट जानना होगा।"
        await tools.ask_clarification(q, ["rate_rupees"])
        return q

    receipt = await send_text(owner, "Ramesh ka 10 crate Salim ko udhaar", "req-d42-ask")
    await drain(app, fakes(interpreter=FakeInterpreter(script, model_reply=True)))
    st = await status(owner, receipt)
    assert st["stage"] == "clarification" and st["recorded"] == []
    assert st["clarification"]["question"].endswith("रेट जानना होगा।")
