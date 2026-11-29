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
    assert st["stage"] == "clarification" and "split" in st["clarification"]["question"]
    assert st["draft_ids"] == [] and superuser_sql("SELECT count(*) FROM draft WHERE kind = 'sale'")[0][0] == 0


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
    """Same conversation UUID under two workspace:actor keys never shares ADK events (no model call)."""
    import uuid

    from google.adk.events import Event
    from google.genai import types

    from app.voice.agent import APP_NAME, AdkGeminiInterpreter, session_user_id
    from app.voice.ports import TurnInput
    from tests.conftest import APP_URL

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
            session = await svc.create_session(app_name=APP_NAME, user_id=session_user_id(turn), session_id=conv)
            event = Event(author="user", content=types.Content(role="user", parts=[types.Part(text=text)]))
            await svc.append_event(session, event)
        sa = await svc.get_session(app_name=APP_NAME, user_id=session_user_id(a), session_id=conv)
        sb = await svc.get_session(app_name=APP_NAME, user_id=session_user_id(b), session_id=conv)
        assert sa is not None and sb is not None
        assert [e.content.parts[0].text for e in sa.events] == ["owner turn"]
        assert [e.content.parts[0].text for e in sb.events] == ["other turn"]
        assert session_user_id(a) == f"{owner.ws}:{a.actor_user_id}"
    finally:
        await interp.aclose()
