"""Stage machine with FAKE STT/interpreter adapters (labelled synthetic) over real PostgreSQL, FFmpeg and drafts."""

from __future__ import annotations

from typing import Any

import pytest

from app.voice.media import find_ffmpeg
from app.voice.ports import ProviderError
from app.voice.runtime import Providers, override_providers
from app.worker import Worker
from tests.conftest import ApiClient, superuser_sql
from tests.test_voice_intake import post_audio
from tests.voice_fakes import (
    FIXTURES,
    GOLDEN_TEXT,
    NO_RATE_TEXT,
    FakeInterpreter,
    FakeSpeechToText,
    extra_scope_script,
    many_sales_script,
    tone_wav,
)


@pytest.fixture(autouse=True)
def _manual_confirm(request: pytest.FixtureRequest) -> None:
    """These tests exercise draft cards; D41 auto-record has its own tests (test_voice_d41.py)."""
    if "app" in request.fixturenames:
        request.getfixturevalue("app").state.settings.voice_auto_record = False


@pytest.fixture
async def market(owner: ApiClient, farmer: dict[str, Any]) -> dict[str, Any]:
    lot = await owner.create_lot(farmer["id"])
    buyer = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    return {"lot": lot, "buyer": buyer, "farmer": farmer}


async def drain(app: Any, providers: Providers) -> int:
    with override_providers(providers):
        return await Worker(app.state.engine, app.state.settings).drain()


def fakes(stt: Any = None, interpreter: Any = None) -> Providers:
    return Providers(stt=stt or FakeSpeechToText(), interpreter=interpreter or FakeInterpreter(), ffmpeg=find_ffmpeg())


async def send_text(c: ApiClient, text: str, crid: str, **extra: Any) -> dict[str, Any]:
    r = await c.post("/api/messages/text", {"client_request_id": crid, "text": text, **extra})
    assert r.status_code == 202, r.text
    return r.json()


async def status(c: ApiClient, receipt: dict[str, Any]) -> dict[str, Any]:
    r = await c.get(f"/api/jobs/{receipt['job_id']}")
    assert r.status_code == 200, r.text
    return r.json()


async def test_golden_text_becomes_one_credit_sale_draft(owner: ApiClient, app: Any, market: dict) -> None:
    receipt = await send_text(owner, GOLDEN_TEXT, "req-golden-001")
    await drain(app, fakes())
    st = await status(owner, receipt)
    assert st["stage"] == "drafted" and st["state"] == "awaiting_confirmation", st
    assert len(st["draft_ids"]) == 1 and st["clarification"] is None
    draft = (await owner.get(f"/api/drafts/{st['draft_ids'][0]}")).json()
    assert draft["kind"] == "sale" and draft["status"] == "awaiting_confirmation"
    p = draft["payload"]
    assert (p["lot_id"], p["buyer_id"]) == (market["lot"]["id"], market["buyer"]["id"])
    assert (p["quantity"], p["rate_rupees"], p["payment_mode"]) == ("12", "340.00", "credit")
    assert p["source_message_id"] == receipt["source_id"]
    assert "408000" in str(draft["preview"]), draft["preview"]
    events = (await owner.get(f"/api/conversations/{receipt['conversation_id']}/events")).json()["items"]
    assert [e["kind"] for e in events] == ["user_text", "draft", "assistant"]
    # the model never posts: nothing is committed until the user confirms
    assert superuser_sql("SELECT count(*) FROM confirmation_receipt WHERE kind = 'sale'")[0][0] == 0
    # re-running the worker does not duplicate work
    assert await drain(app, fakes()) == 0
    assert superuser_sql("SELECT count(*) FROM draft WHERE kind = 'sale'")[0][0] == 1


async def test_missing_rate_asks_only_for_rate_and_keeps_blocked_draft(
    owner: ApiClient, app: Any, market: dict
) -> None:
    receipt = await send_text(owner, NO_RATE_TEXT, "req-norate-01")
    await drain(app, fakes())
    st = await status(owner, receipt)
    assert st["stage"] == "clarification" and st["clarification"]["missing_fields"] == ["rate_rupees"], st
    assert len(st["draft_ids"]) == 1
    draft = (await owner.get(f"/api/drafts/{st['draft_ids'][0]}")).json()
    assert draft["status"] == "blocked" and draft["preview"]["missing_fields"] == ["rate_rupees"]


async def test_audio_pipeline_converts_with_ffmpeg_and_transcribes(owner: ApiClient, app: Any, market: dict) -> None:
    stt = FakeSpeechToText()
    r = await post_audio(owner, (FIXTURES / "golden_hi_tts.webm").read_bytes(), "req-audio-pipe1")
    receipt = r.json()
    await drain(app, fakes(stt=stt))
    st = await status(owner, receipt)
    assert st["stage"] == "drafted", st
    assert st["transcript"]["text"] == GOLDEN_TEXT and st["transcript"]["provider"] == "fake-stt"
    assert 3000 < st["duration_ms"] < 15000
    assert stt.received[0][:4] == b"RIFF"
    rows = superuser_sql(
        "SELECT a.content_type FROM source_message s JOIN artifact a ON a.id = s.media_artifact_id WHERE s.id = %s",
        (receipt["source_id"],),
    )
    assert rows == [("audio/wav",)]
    tr = superuser_sql("SELECT provider_request_id, language_code FROM transcript")
    assert tr == [("fake-1", "hi-IN")]


async def test_long_audio_is_preserved_and_rejected_never_truncated(owner: ApiClient, app: Any) -> None:
    stt = FakeSpeechToText()
    data = tone_wav(31)
    r = await post_audio(owner, data, "req-audio-long2", content_type="audio/wav")
    receipt = r.json()
    await drain(app, fakes(stt=stt))
    st = await status(owner, receipt)
    assert (st["stage"], st["state"]) == ("rejected", "too_long")
    assert "shorter note" in st["clarification"]["question"] and st["duration_ms"] >= 31000
    assert stt.calls == 0 and st["draft_ids"] == []
    size = superuser_sql("SELECT a.size_bytes FROM source_message s JOIN artifact a ON a.id = s.artifact_id")
    assert size == [(len(data),)]


async def test_retryable_provider_failure_is_visible_and_never_invents(
    owner: ApiClient, app: Any, market: dict
) -> None:
    errors = [ProviderError("gemini", "Model call failed (503).", retryable=True, status=503)]
    receipt = await send_text(owner, GOLDEN_TEXT, "req-retry-0001")
    interp = FakeInterpreter(errors=errors)
    await drain(app, fakes(interpreter=interp))
    st = await status(owner, receipt)
    assert st["state"] == "retry_scheduled" and st["stage"] == "transcribed" and st["draft_ids"] == []
    assert st["error"]["code"] == "provider_unavailable"
    superuser_sql("UPDATE job SET next_attempt_at = now() WHERE id = %s", (receipt["job_id"],))
    await drain(app, fakes(interpreter=interp))
    st = await status(owner, receipt)
    assert st["stage"] == "drafted" and len(st["draft_ids"]) == 1


async def test_exhausted_retries_fail_visibly(owner: ApiClient, app: Any) -> None:
    receipt = await send_text(owner, GOLDEN_TEXT, "req-dead-00001")
    superuser_sql("UPDATE job SET max_attempts = 1 WHERE id = %s", (receipt["job_id"],))
    interp = FakeInterpreter(errors=[ProviderError("gemini", "quota", retryable=True, status=429)])
    await drain(app, fakes(interpreter=interp))
    st = await status(owner, receipt)
    assert (st["stage"], st["state"]) == ("failed", "failed") and st["error"]["code"] == "provider_unavailable"
    assert st["draft_ids"] == []
    events = (await owner.get(f"/api/conversations/{receipt['conversation_id']}/events")).json()["items"]
    assert events[-1]["kind"] == "error"


async def test_ambiguous_buyer_lists_candidates(owner: ApiClient, app: Any, market: dict) -> None:
    await owner.create_party("Salim", ["buyer"], locality="Okhla")
    receipt = await send_text(owner, GOLDEN_TEXT, "req-ambig-0001")
    await drain(app, fakes())
    st = await status(owner, receipt)
    assert st["stage"] == "clarification" and st["draft_ids"] == []
    assert st["clarification"]["missing_fields"] == ["buyer"]
    assert len(st["clarification"]["candidates"]["buyer"]) == 2


async def test_more_than_ten_instructions_asks_to_split(owner: ApiClient, app: Any, market: dict) -> None:
    receipt = await send_text(owner, "gyarah bikri", "req-many-00001")
    await drain(app, fakes(interpreter=FakeInterpreter(many_sales_script)))
    st = await status(owner, receipt)
    assert st["stage"] == "clarification" and "At most 10 entries per note" in st["clarification"]["question"]
    assert len(st["draft_ids"]) == 10 and superuser_sql("SELECT count(*) FROM draft WHERE kind = 'sale'")[0][0] == 10


async def test_model_supplied_workspace_and_foreign_lot_are_ignored(
    owner: ApiClient, app: Any, market: dict, client_factory: Any
) -> None:
    other = client_factory()
    await other.login("+919800000555")
    await other.create_workspace("Other Traders")
    f2 = await other.create_party("Mohan", ["farmer"], locality="X")
    await other.create_lot(f2["id"])
    lot2 = await other.create_lot(f2["id"])
    assert lot2["short_ref"] != market["lot"]["short_ref"]
    script = extra_scope_script(other.ws or "", lot2["short_ref"])
    receipt = await send_text(owner, "foreign lot", "req-scope-0002")
    await drain(app, fakes(interpreter=FakeInterpreter(script)))
    st = await status(owner, receipt)
    assert st["draft_ids"] == [] and st["stage"] == "clarification"
    interp = superuser_sql("SELECT interpretation FROM source_message WHERE id = %s", (receipt["source_id"],))[0][0]
    assert sorted(interp["rejected_fields"]) == ["actor_user_id", "gross_paise", "workspace_id"]
    proposal = interp["proposals"][0]
    assert "lot_id" not in proposal["fields"] and "lot" in proposal["problems"]
    assert superuser_sql("SELECT count(*) FROM draft WHERE workspace_id = %s AND kind = 'sale'", (other.ws,)) == [(0,)]


async def test_follow_up_reply_reaches_interpreter_with_reply_target(owner: ApiClient, app: Any, market: dict) -> None:
    interp = FakeInterpreter()
    first = await send_text(owner, NO_RATE_TEXT, "req-follow-001")
    await drain(app, fakes(interpreter=interp))
    draft_id = (await status(owner, first))["draft_ids"][0]
    second = await send_text(owner, "teen sau tees", "req-follow-002", reply_to_draft_id=draft_id)
    assert second["conversation_id"] == first["conversation_id"]
    await drain(app, fakes(interpreter=interp))
    assert interp.turns[-1].reply_to_draft_id == draft_id
    assert interp.turns[-1].conversation_id == first["conversation_id"]


async def actor_for(c: ApiClient) -> Any:
    from uuid import UUID

    from app.identity import Actor

    me = (await c.get("/api/auth/me", ws=False)).json()
    return Actor(UUID(me["user"]["id"]), UUID(int=0), False, None, None, None)


async def test_amount_received_finer_than_paise_is_rejected_not_rounded(
    owner: ApiClient, app: Any, market: dict
) -> None:
    from uuid import UUID

    from app.voice.tools import ToolScope

    scope = ToolScope(app.state.engine, await actor_for(owner), UUID(owner.ws))
    common: dict[str, Any] = {
        "farmer_query": "Ramesh",
        "crop": "tamatar",
        "buyer_query": "Salim",
        "quantity": "1",
        "unit": "crate",
        "rate_rupees": "100",
        "payment_mode": "cash",
    }
    bad = await scope.propose_sale(**common, amount_received_rupees="1000.555")
    assert "amount_received_rupees" in bad["problems"]
    ok = await scope.propose_sale(**common, amount_received_rupees="100.50")
    assert ok["status"] == "ready" and scope.proposals[-1]["fields"]["amount_received_paise"] == "10050"


async def test_adk_sessions_are_keyed_by_workspace_and_actor(owner: ApiClient, client_factory: Any) -> None:
    """Same conversation UUID under two workspace:actor keys never shares ADK events, and RLS on adk.* hides
    another tenant's session from the runtime role even when it asks for that key (no model call)."""
    import uuid

    from google.adk.events import Event
    from google.genai import types

    from app.voice.agent import APP_NAME, AdkGeminiInterpreter, adk_scope, session_user_id
    from app.voice.ports import TurnInput
    from tests.conftest import APP_URL, app_connection

    other = client_factory()
    await other.login("+919800000777")
    await other.create_workspace("Other Traders")
    conv = str(uuid.uuid4())
    a = TurnInput(owner.ws or "", str((await actor_for(owner)).user_id), conv, "s", "x")
    b = TurnInput(other.ws or "", str((await actor_for(other)).user_id), conv, "s", "x")
    interp = AdkGeminiInterpreter("unused-key", APP_URL)
    try:
        svc = interp.sessions
        for turn, text in ((a, "owner turn"), (b, "other turn")):
            with adk_scope(turn.workspace_id, turn.actor_user_id):
                session = await svc.create_session(app_name=APP_NAME, user_id=session_user_id(turn), session_id=conv)
                event = Event(author="user", content=types.Content(role="user", parts=[types.Part(text=text)]))
                await svc.append_event(session, event)
        with adk_scope(a.workspace_id, a.actor_user_id):
            sa = await svc.get_session(app_name=APP_NAME, user_id=session_user_id(a), session_id=conv)
            stolen = await svc.get_session(app_name=APP_NAME, user_id=session_user_id(b), session_id=conv)
        with adk_scope(b.workspace_id, b.actor_user_id):
            sb = await svc.get_session(app_name=APP_NAME, user_id=session_user_id(b), session_id=conv)
        assert sa is not None and sb is not None and stolen is None
        assert [e.content.parts[0].text for e in sa.events] == ["owner turn"]
        assert [e.content.parts[0].text for e in sb.events] == ["other turn"]
        assert session_user_id(a) == f"{owner.ws}:{a.actor_user_id}"
        # without the trusted scope the ADK store yields nothing and refuses writes
        assert await svc.get_session(app_name=APP_NAME, user_id=session_user_id(a), session_id=conv) is None
    finally:
        await interp.aclose()
    conn = await app_connection(owner.ws, a.actor_user_id)
    try:
        cur = await conn.execute("SELECT user_id FROM adk.sessions UNION ALL SELECT user_id FROM adk.events")
        rows = {r[0] for r in await cur.fetchall()}
        assert rows == {session_user_id(a)}
        cur = await conn.execute("SELECT count(*) FROM adk.events WHERE user_id = %s", (session_user_id(b),))
        assert (await cur.fetchone())[0] == 0
    finally:
        await conn.close()
    assert superuser_sql("SELECT count(*) FROM adk.events WHERE session_id = %s", (conv,)) == [(2,)]


async def test_adk_session_events_survive_a_new_engine(owner: ApiClient) -> None:
    """ADK-02: a fresh service/engine (restart) reads the persisted session events."""
    import uuid

    from google.adk.events import Event
    from google.genai import types

    from app.voice.agent import APP_NAME, AdkGeminiInterpreter, adk_scope
    from tests.conftest import APP_URL

    uid = str((await actor_for(owner)).user_id)
    key, conv = f"{owner.ws}:{uid}", str(uuid.uuid4())
    first = AdkGeminiInterpreter("unused-key", APP_URL)
    with adk_scope(owner.ws or "", uid):
        session = await first.sessions.create_session(app_name=APP_NAME, user_id=key, session_id=conv)
        for text in ("turn one", "turn two"):
            ev = Event(author="user", content=types.Content(role="user", parts=[types.Part(text=text)]))
            await first.sessions.append_event(session, ev)
    await first.aclose()
    second = AdkGeminiInterpreter("unused-key", APP_URL)
    try:
        with adk_scope(owner.ws or "", uid):
            again = await second.sessions.get_session(app_name=APP_NAME, user_id=key, session_id=conv)
        assert again is not None and [e.content.parts[0].text for e in again.events] == ["turn one", "turn two"]
    finally:
        await second.aclose()


async def test_model_turn_holds_no_transaction_and_turns_are_serialised(
    owner: ApiClient, app: Any, market: dict
) -> None:
    import asyncio

    from tests.voice_fakes import golden_script

    seen: dict[str, Any] = {"active": 0, "max": 0, "idle_in_tx": [], "lease": []}

    async def script(turn: Any, tools: Any) -> str:
        seen["active"] += 1
        seen["max"] = max(seen["max"], seen["active"])
        seen["idle_in_tx"].append(
            superuser_sql(
                "SELECT count(*) FROM pg_stat_activity WHERE usename = 'scribe_app' "
                "AND state LIKE 'idle in transaction%%'"
            )[0][0]
        )
        seen["lease"].append(
            superuser_sql(
                "SELECT turn_lease_holder IS NOT NULL FROM conversation WHERE id = %s", (turn.conversation_id,)
            )[0][0]
        )
        await asyncio.sleep(0.3)
        reply = await golden_script(turn, tools)
        seen["active"] -= 1
        return reply

    a = await send_text(owner, GOLDEN_TEXT, "req-lease-0001")
    b = await send_text(owner, GOLDEN_TEXT.replace("chalees", "tees"), "req-lease-0002")
    providers = fakes(interpreter=FakeInterpreter(script))
    with override_providers(providers):
        w1 = Worker(app.state.engine, app.state.settings, worker_id="lease-w1")
        w2 = Worker(app.state.engine, app.state.settings, worker_id="lease-w2")
        await asyncio.gather(w1.drain(), w2.drain())
    assert seen["max"] == 1 and len(seen["lease"]) == 2 and all(seen["lease"])
    c = await send_text(owner, GOLDEN_TEXT + ", dusri gaadi", "req-lease-0003")
    seen["idle_in_tx"].clear()
    await drain(app, providers)
    # with a single worker and no other activity, nothing sits in an open transaction during the model turn
    assert seen["idle_in_tx"] == [0]
    assert (await status(owner, c))["stage"] == "drafted"
    assert superuser_sql("SELECT turn_lease_holder FROM conversation") == [(None,)]
    assert (await status(owner, a))["stage"] == "drafted" and (await status(owner, b))["stage"] == "drafted"


async def test_ambiguous_comma_number_is_clarified_never_guessed(owner: ApiClient, app: Any, market: dict) -> None:
    from app.voice.tools import _exact_number

    assert [_exact_number(v) for v in ("1,20,000", "120,000", "12,00,000", "1,200,000")] == [
        "120000",
        "120000",
        "1200000",
        "1200000",
    ]
    assert [_exact_number(v) for v in ("12,5", "1,2", "12,50", "1,00", "1,2000")] == [None] * 5

    async def script(turn: Any, tools: Any) -> str:
        await tools.propose_sale(
            farmer_query="Ramesh",
            crop="tamatar",
            buyer_query="Salim",
            quantity="12,5",
            unit="crate",
            rate_rupees="340",
            payment_mode="credit",
        )
        return "ok"

    receipt = await send_text(owner, "Ramesh ka tamatar 12,5 crate", "req-comma-0001")
    await drain(app, fakes(interpreter=FakeInterpreter(script)))
    st = await status(owner, receipt)
    assert st["stage"] == "clarification" and st["draft_ids"] == []
    assert st["clarification"]["missing_fields"] == ["quantity"] and "12,5" in st["clarification"]["question"]


async def test_model_save_claim_is_replaced_by_deterministic_draft_text(
    owner: ApiClient, app: Any, market: dict
) -> None:
    from tests.voice_fakes import golden_script

    async def script(turn: Any, tools: Any) -> str:
        await golden_script(turn, tools)
        return "Sale record kar li hai, ho gaya!"

    receipt = await send_text(owner, GOLDEN_TEXT, "req-honest-001")
    await drain(app, fakes(interpreter=FakeInterpreter(script)))
    st = await status(owner, receipt)
    assert st["stage"] == "drafted"
    reply = st["reply"]
    assert reply.startswith("Draft ready (not saved yet): Sale 12 crate Tomato to Salim at ₹340.00/crate = ₹4,080.00")
    assert "credit" in reply and "Review and confirm to save." in reply and "record kar" not in reply
    events = (await owner.get(f"/api/conversations/{receipt['conversation_id']}/events")).json()["items"]
    assistant = [e for e in events if e["kind"] == "assistant"]
    assert [e["body"]["text"] for e in assistant] == [reply] and assistant[0]["body"]["generated"] == "server"
    assert all("record kar" not in str(e["body"]) for e in events)


async def test_clarification_with_save_claim_is_neutralised(owner: ApiClient, app: Any, market: dict) -> None:
    from app.voice.replies import claims_save, guard_question

    async def script(turn: Any, tools: Any) -> str:
        await tools.ask_clarification("Which buyer?", ["buyer"])
        return "Sale darj ho gaya, buyer kaun hai?"

    receipt = await send_text(owner, "kuch bikri", "req-honest-002")
    await drain(app, fakes(interpreter=FakeInterpreter(script)))
    st = await status(owner, receipt)
    assert st["stage"] == "clarification" and st["draft_ids"] == []
    assert st["clarification"]["question"] == "Please tell me the buyer." == st["reply"]
    for claim in ("Saved.", "record kar diya", "सेल दर्ज हो गई", "entry ho gayi", "Posted to ledger"):
        assert claims_save(claim) and guard_question(claim, "Q?") == "Q?"
    assert guard_question("Rate kitna hai?", "Q?") == "Rate kitna hai?"
