"""Voice corrections of saved records (D41 auto-record + propose_correction -> amendment). FAKE model (labelled
synthetic) over real PostgreSQL; one LIVE Gemini check, skipped without GEMINI_API_KEY."""

from __future__ import annotations

import os
from typing import Any

import pytest

from tests.conftest import APP_URL, CHARGES, ApiClient, superuser_sql
from tests.test_voice_d40 import script_of
from tests.test_voice_pipeline import drain, fakes, send_text, status
from tests.voice_fakes import FakeInterpreter

NO_TRANSPORT = {**CHARGES, "transport": {"basis": "none"}}
GEMINI = os.environ.get("GEMINI_API_KEY", "")
needs_gemini = pytest.mark.skipif(not GEMINI, reason="GEMINI_API_KEY not set; live Gemini/ADK check skipped")


@pytest.fixture(autouse=True)
def _auto(app: Any) -> None:
    app.state.settings.voice_auto_record = True


@pytest.fixture
async def trader(client_factory: Any) -> ApiClient:
    c = client_factory()
    await c.login("+919812340077")
    await c.create_workspace("Correction Traders", charges=NO_TRANSPORT)
    return c


async def run(c: ApiClient, app: Any, text: str, crid: str, script: Any) -> dict[str, Any]:
    receipt = await send_text(c, text, crid)
    await drain(app, fakes(interpreter=FakeInterpreter(script)))
    return await status(c, receipt)


def receipts(ws: str, kind: str) -> int:
    return superuser_sql("SELECT count(*) FROM confirmation_receipt WHERE workspace_id = %s AND kind = %s", (ws, kind))[
        0
    ][0]


def lots_of(ws: str, farmer: str) -> list[tuple[str, str]]:
    rows = superuser_sql(
        "SELECT l.id::text FROM lot l JOIN party p ON p.id = l.farmer_id "
        "WHERE l.workspace_id = %s AND p.display_name = %s ORDER BY l.created_at",
        (ws, farmer),
    )
    return [r[0] for r in rows]


async def lot_state(c: ApiClient, lot_id: str) -> tuple[str, str]:
    lot = (await c.get(f"/api/lots/{lot_id}")).json()
    return lot["received_quantity"], lot["available_quantity"]


def arrival(name: str, qty: str) -> Any:
    return script_of(
        ("propose_party", {"display_name": name, "role": "farmer"}),
        ("propose_arrival", {"farmer_query": name, "crop": "tamatar", "quantity": qty, "unit": "crate"}),
    )


async def test_arrival_fix_before_any_sale_keeps_the_same_lot(trader: ApiClient, app: Any) -> None:
    st = await run(trader, app, "Ganesh ka 50 crate tamatar aaya", "req-corr-arr-1", arrival("Ganesh", "50"))
    assert receipts(trader.ws, "lot_intake") == 1, st
    [lot_id] = lots_of(trader.ws, "Ganesh")
    assert await lot_state(trader, lot_id) == ("50", "50")
    st = await run(
        trader,
        app,
        "Ganesh ka 50 nahi 55 crate tha",
        "req-corr-arr-2",
        script_of(("propose_correction", {"record": "arrival", "party_query": "Ganesh", "quantity": "55"})),
    )
    assert receipts(trader.ws, "amendment") == 1, st
    assert [r["kind"] for r in st["recorded"]] == ["amendment"] and st["drafts"] == [], st
    assert lots_of(trader.ws, "Ganesh") == [lot_id]
    assert await lot_state(trader, lot_id) == ("55", "55")
    assert superuser_sql("SELECT status FROM draft WHERE workspace_id = %s AND kind = 'lot_intake'", (trader.ws,)) == [
        ("committed",)
    ]


async def test_arrival_correction_below_sold_quantity_is_refused(trader: ApiClient, app: Any) -> None:
    await trader.create_party("Salim", ["buyer"], locality="Azadpur")
    await run(trader, app, "Ramesh ka 40 crate tamatar aaya", "req-corr-below-1", arrival("Ramesh", "40"))
    sale = {
        "farmer_query": "Ramesh",
        "crop": "tamatar",
        "buyer_query": "Salim",
        "quantity": "20",
        "unit": "crate",
        "rate_rupees": "400",
        "payment_mode": "udhaar",
    }
    await run(
        trader, app, "Ramesh ka 20 crate Salim ko 400 udhaar", "req-corr-below-2", script_of(("propose_sale", sale))
    )
    assert receipts(trader.ws, "sale") == 1
    [lot_id] = lots_of(trader.ws, "Ramesh")
    assert await lot_state(trader, lot_id) == ("40", "20")
    st = await run(
        trader,
        app,
        "Ramesh ka 40 nahi 15 crate tha",
        "req-corr-below-3",
        script_of(("propose_correction", {"record": "arrival", "party_query": "Ramesh", "quantity": "15"})),
    )
    assert receipts(trader.ws, "amendment") == 0, st
    assert superuser_sql(
        "SELECT count(*) FROM draft WHERE workspace_id = %s AND kind = 'amendment' AND status = 'committed'",
        (trader.ws,),
    ) == [(0,)]
    assert await lot_state(trader, lot_id) == ("40", "20")
    assert lots_of(trader.ws, "Ramesh") == [lot_id]
    assert st["recorded"] == [] and st["stage"] == "clarification", st
    assert "20" in st["reply"] and "15" in st["reply"] and "Recorded" not in st["reply"], st["reply"]


async def test_same_note_self_correction_records_one_lot(trader: ApiClient, app: Any) -> None:
    st = await run(trader, app, "Ganesh ka 50 nahi 55 crate tamatar aaya", "req-corr-self", arrival("Ganesh", "55"))
    assert receipts(trader.ws, "lot_intake") == 1 and receipts(trader.ws, "amendment") == 0, st
    [lot_id] = lots_of(trader.ws, "Ganesh")
    assert await lot_state(trader, lot_id) == ("55", "55")


async def test_sale_rate_correction_updates_sale_value(trader: ApiClient, app: Any) -> None:
    salim = await trader.create_party("Salim", ["buyer"], locality="Azadpur")
    await run(trader, app, "Ramesh ka 40 crate tamatar aaya", "req-corr-rate-1", arrival("Ramesh", "40"))
    sale = {
        "farmer_query": "Ramesh",
        "crop": "tamatar",
        "buyer_query": "Salim",
        "quantity": "12",
        "unit": "crate",
        "rate_rupees": "500",
        "payment_mode": "udhaar",
    }
    await run(
        trader, app, "Ramesh ka 12 crate Salim ko 500 udhaar", "req-corr-rate-2", script_of(("propose_sale", sale))
    )
    balances = (await trader.get(f"/api/parties/{salim['id']}/balances")).json()["balances"]
    assert balances["buyer_receivable_paise"] == "600000"
    st = await run(
        trader,
        app,
        "Salim wala rate 500 nahi 450 tha",
        "req-corr-rate-3",
        script_of(("propose_correction", {"record": "sale", "party_query": "Salim", "rate_rupees": "450"})),
    )
    assert receipts(trader.ws, "amendment") == 1 and [r["kind"] for r in st["recorded"]] == ["amendment"], st
    sales = superuser_sql(
        "SELECT rate_rupees::text, gross_paise, quantity::text FROM sale WHERE workspace_id = %s ORDER BY created_at",
        (trader.ws,),
    )
    assert sales == [("500.00", 600000, "12.000"), ("450.00", 540000, "12.000")]  # the original is kept
    balances = (await trader.get(f"/api/parties/{salim['id']}/balances")).json()["balances"]
    assert balances["buyer_receivable_paise"] == "540000"
    [lot_id] = lots_of(trader.ws, "Ramesh")
    assert await lot_state(trader, lot_id) == ("40", "28")


@needs_gemini
async def test_live_gemini_arrival_correction_ends_at_55(trader: ApiClient, app: Any) -> None:
    from app.voice.agent import AdkGeminiInterpreter
    from app.voice.media import find_ffmpeg
    from app.voice.runtime import Providers
    from tests.test_voice_live import drain_live

    async def live(text: str, crid: str) -> dict[str, Any]:
        interp = AdkGeminiInterpreter(GEMINI, APP_URL)
        try:
            receipt = await send_text(trader, text, crid)
            await drain_live(app, Providers(stt=None, interpreter=interp, ffmpeg=find_ffmpeg()))
        finally:
            await interp.aclose()
        st = await status(trader, receipt)
        row = superuser_sql("SELECT interpretation FROM source_message WHERE id = %s", (receipt["source_id"],))[0][0]
        print(f"gemini [{text[:30]}] tools={(row or {}).get('raw', {}).get('tool_calls')} reply={st['reply']!r}")
        return st

    st = await live("गणेश नया फार्मर है, गणेश का 50 क्रेट टमाटर आया है।", "req-live-corr-arr-1")
    lots = superuser_sql("SELECT id::text FROM lot WHERE workspace_id = %s", (trader.ws,))
    assert len(lots) == 1, st["reply"]
    lot_id = lots[0][0]
    assert await lot_state(trader, lot_id) == ("50", "50"), st["reply"]
    st = await live("माफ़ करना, गणेश 50 नहीं, 55 क्रेट लाया था", "req-live-corr-arr-2")
    assert superuser_sql("SELECT count(*) FROM lot WHERE workspace_id = %s", (trader.ws,)) == [(1,)], st["reply"]
    assert await lot_state(trader, lot_id) == ("55", "55"), st["reply"]


async def test_voice_undo_is_surfaced_as_a_recorded_reversal(trader: ApiClient, app: Any) -> None:
    ws = trader.ws
    await run(trader, app, "Ganesh 50 crate tamatar laya", "req-undo-1", arrival("Ganesh", "50"))
    st = await run(trader, app, "pichli entry galat hai, hata do", "req-undo-2", script_of(("undo_last", {})))
    assert st["stage"] == "drafted", st
    kinds = [r["kind"] for r in st["recorded"]]
    assert kinds == ["amendment"], st
    assert receipts(ws, "amendment") == 1


async def test_model_question_without_tools_is_a_clarification(trader: ApiClient, app: Any) -> None:
    async def ask(turn: Any, tools: Any) -> str:
        q = "गणेश के टमाटर सुरेश ट्रेडर्स को बेचने के लिए, मुझे प्रति क्रेट का रेट जानना होगा।"
        await tools.ask_clarification(q, ["rate_rupees"])
        return q

    receipt = await send_text(trader, "Ganesh ke 5 crate Suresh ko udhaar", "req-ask-1")
    await drain(app, fakes(interpreter=FakeInterpreter(ask, model_reply=True)))
    st = await status(trader, receipt)
    assert st["stage"] == "clarification", st
    assert "रेट" in (st.get("clarification") or {}).get("question", ""), st


async def test_snapshot_stock_after_sale_correction_matches_lot(trader: ApiClient, app: Any) -> None:
    from uuid import UUID

    from app.identity import Actor
    from app.voice.context import build_snapshot

    await run(trader, app, "Vignesh 20 crate tamatar laya", "req-snap-1", arrival("Vignesh", "20"))
    await run(
        trader,
        app,
        "Vignesh ke 10 crate Suresh ko 500 udhaar",
        "req-snap-2",
        script_of(
            ("propose_party", {"display_name": "Suresh Traders", "role": "buyer"}),
            (
                "propose_sale",
                {
                    "buyer_query": "Suresh Traders",
                    "farmer_query": "Vignesh",
                    "crop": "tamatar",
                    "quantity": "10",
                    "rate_rupees": "500",
                    "payment_mode": "credit",
                },
            ),
        ),
    )
    await run(
        trader,
        app,
        "Suresh wali sale 8 crate thi, 10 nahi",
        "req-snap-3",
        script_of(("propose_correction", {"record": "sale", "party_query": "Suresh Traders", "quantity": "8"})),
    )
    lot_id = lots_of(trader.ws, "Vignesh")[0]
    received, available = await lot_state(trader, lot_id)
    assert (received, available) == ("20", "12")
    conv, user = superuser_sql(
        "SELECT conversation_id::text, actor_user_id::text FROM source_message WHERE workspace_id = %s LIMIT 1",
        (trader.ws,),
    )[0]
    actor = Actor(
        user_id=UUID(user),
        session_id=UUID(int=0),
        is_sample=False,
        phone=None,
        display_name=None,
        preferred_language=None,
    )
    text = await build_snapshot(app.state.engine, actor, UUID(trader.ws), UUID(conv))
    assert "available 12 crate" in text, text


async def test_answer_that_patches_and_reproposes_records_one_sale(trader: ApiClient, app: Any) -> None:
    """Regression (gemini-3.8-flash): the rate answer both patched the held sale draft and proposed the full sale,
    which recorded two identical sales. The held draft must be closed instead."""
    ws = trader.ws
    await run(trader, app, "Ganesh 50 crate tamatar laya", "req-twin-1", arrival("Ganesh", "50"))
    await run(
        trader,
        app,
        "Ganesh ke 5 crate Suresh ko udhaar",
        "req-twin-2",
        script_of(
            ("propose_party", {"display_name": "Suresh Traders", "role": "buyer"}),
            (
                "propose_sale",
                {
                    "farmer_query": "Ganesh",
                    "crop": "tamatar",
                    "buyer_query": "Suresh Traders",
                    "quantity": "5",
                    "payment_mode": "credit",
                },
            ),
        ),
    )
    await run(
        trader,
        app,
        "450 rupaye crate",
        "req-twin-3",
        script_of(
            (
                "propose_sale",
                {
                    "farmer_query": "Ganesh",
                    "crop": "tamatar",
                    "buyer_query": "Suresh Traders",
                    "quantity": "5",
                    "rate_rupees": "450",
                    "payment_mode": "credit",
                },
            ),
            ("patch_draft", {"rate_rupees": "450"}),
        ),
    )
    assert receipts(ws, "sale") == 1
    open_sales = superuser_sql(
        "SELECT count(*) FROM draft WHERE workspace_id = %s AND kind = 'sale' AND status IN "
        "('awaiting_confirmation', 'blocked')",
        (ws,),
    )[0][0]
    assert open_sales == 0


async def test_reply_claiming_an_open_entry_was_saved_shows_the_server_question(client_factory: Any, app: Any) -> None:
    """Production case: lots blocked for labour/transport amounts, but the model wrote that the arrivals were
    recorded. The open entries must surface the server's question, never the false claim."""
    c = client_factory()
    await c.login("+919812340078")
    await c.create_workspace(
        "Per Lot Charges",
        charges={
            **CHARGES,
            "labour": {"basis": "flat_per_lot", "payer": "farmer", "rate_rupees": None, "unit": None},
            "transport": {"basis": "per_lot_confirmed", "payer": "buyer"},
        },
    )

    async def claims(turn: Any, tools: Any) -> str:
        await tools.propose_party(display_name="Ganesh", role="farmer")
        await tools.propose_arrival(farmer_query="Ganesh", crop="tamatar", quantity="50", unit="crate")
        return "गणेश के लिए 50 क्रेट टमाटर की आवक दर्ज कर ली गई है।"

    receipt = await send_text(c, "Ganesh 50 crate tamatar laya", "req-claim-open-1")
    await drain(app, fakes(interpreter=FakeInterpreter(claims, model_reply=True)))
    st = await status(c, receipt)
    question = (st.get("clarification") or {}).get("question", "")
    assert st["stage"] == "clarification", st
    assert "दर्ज कर ली गई" not in question, question
    assert receipts(c.ws, "lot_intake") == 0
