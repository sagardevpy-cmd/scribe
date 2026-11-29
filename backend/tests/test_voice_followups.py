# ruff: noqa: F811  (the `market` fixture is imported from test_voice_pipeline)
"""Follow-ups, targeting, deferred buyer creation, repeats and provider edge cases (FAKE STT/model, real DB)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.voice.ports import ProviderError
from app.voice.sarvam import SarvamSpeechToText
from tests.conftest import ApiClient, superuser_sql
from tests.test_voice_intake import post_audio
from tests.test_voice_pipeline import drain, fakes, market, send_text, status  # noqa: F401
from tests.voice_fakes import FIXTURES, GOLDEN_TEXT, NO_RATE_TEXT, FakeInterpreter, FakeSpeechToText, golden_script


@pytest.fixture(autouse=True)
def _manual_confirm(request: pytest.FixtureRequest) -> None:
    """These tests exercise draft cards; D41 auto-record has its own tests (test_voice_d41.py)."""
    if "app" in request.fixturenames:
        request.getfixturevalue("app").state.settings.voice_auto_record = False


async def followup_script(turn: Any, tools: Any) -> str:
    text = turn.text.lower()
    if text.startswith("cancel"):
        await tools.cancel_draft()
    elif "teen sau tees" in text and "ramesh" not in text:
        await tools.patch_draft(rate_rupees="330", draft_id="00000000-0000-0000-0000-000000000000")
    else:
        await golden_script(turn, tools)
    return "Ho gaya, record kar liya."


async def first_draft(owner: ApiClient, app: Any, interp: FakeInterpreter, text: str, crid: str) -> dict:
    receipt = await send_text(owner, text, crid)
    await drain(app, fakes(interpreter=interp))
    st = await status(owner, receipt)
    return (await owner.get(f"/api/drafts/{st['draft_ids'][0]}")).json()


async def test_reply_patches_only_the_rate_and_invalidates_old_card(owner: ApiClient, app: Any, market: dict) -> None:
    interp = FakeInterpreter(followup_script)
    before = await first_draft(owner, app, interp, NO_RATE_TEXT, "req-patch-0001")
    assert before["status"] == "blocked" and before["payload"]["rate_rupees"] is None
    receipt = await send_text(owner, "Rate teen sau tees", "req-patch-0002", reply_to_draft_id=before["id"])
    await drain(app, fakes(interpreter=interp))
    st = await status(owner, receipt)
    after = (await owner.get(f"/api/drafts/{before['id']}")).json()
    assert st["stage"] == "drafted" and st["draft_ids"] == [before["id"]]
    assert after["revision"] == before["revision"] + 1 and after["preview_hash"] != before["preview_hash"]
    changed = {k for k in after["payload"] if after["payload"][k] != before["payload"][k]}
    assert changed == {"rate_rupees"} and after["payload"]["rate_rupees"] == "330.00"
    assert st["reply"].startswith("Draft updated (not saved yet)") and "record kar" not in st["reply"]
    stale = await owner.confirm(before)
    assert stale.status_code == 409
    interp_row = superuser_sql("SELECT interpretation FROM source_message WHERE id = %s", (receipt["source_id"],))
    assert "draft_id" in interp_row[0][0]["rejected_fields"]


async def test_unique_open_draft_is_the_target_without_reply(owner: ApiClient, app: Any, market: dict) -> None:
    interp = FakeInterpreter(followup_script)
    draft = await first_draft(owner, app, interp, NO_RATE_TEXT, "req-patch-0101")
    receipt = await send_text(owner, "rate teen sau tees", "req-patch-0102")
    await drain(app, fakes(interpreter=interp))
    assert (await status(owner, receipt))["draft_ids"] == [draft["id"]]
    assert (await owner.get(f"/api/drafts/{draft['id']}")).json()["payload"]["rate_rupees"] == "330.00"


async def test_two_open_drafts_require_a_choice(owner: ApiClient, app: Any, market: dict) -> None:
    interp = FakeInterpreter(followup_script)
    d1 = await first_draft(owner, app, interp, NO_RATE_TEXT, "req-patch-0201")
    d2 = await first_draft(owner, app, interp, NO_RATE_TEXT + " dusra", "req-patch-0202")
    receipt = await send_text(owner, "rate teen sau tees", "req-patch-0203")
    await drain(app, fakes(interpreter=interp))
    st = await status(owner, receipt)
    assert st["stage"] == "clarification" and st["clarification"]["missing_fields"] == ["draft"]
    assert {c["ref"] for c in st["clarification"]["candidates"]["draft"]} == {d1["id"], d2["id"]}
    for d in (d1, d2):
        assert (await owner.get(f"/api/drafts/{d['id']}")).json()["revision"] == 1
    # naming the draft explicitly in the text resolves it
    explicit = await send_text(owner, f"rate teen sau tees {d2['id']}", "req-patch-0204")
    await drain(app, fakes(interpreter=interp))
    assert (await status(owner, explicit))["draft_ids"] == [d2["id"]]
    assert (await owner.get(f"/api/drafts/{d1['id']}")).json()["revision"] == 1


async def test_cancel_by_reply(owner: ApiClient, app: Any, market: dict) -> None:
    interp = FakeInterpreter(followup_script)
    draft = await first_draft(owner, app, interp, GOLDEN_TEXT, "req-cancel-001")
    receipt = await send_text(owner, "cancel karo", "req-cancel-002", reply_to_draft_id=draft["id"])
    await drain(app, fakes(interpreter=interp))
    st = await status(owner, receipt)
    assert (await owner.get(f"/api/drafts/{draft['id']}")).json()["status"] == "cancelled"
    assert st["reply"].startswith("Draft cancelled") and "Nothing was saved" in st["reply"]


async def test_unknown_buyer_resumes_sale_after_party_confirmation(owner: ApiClient, app: Any, market: dict) -> None:
    async def script(turn: Any, tools: Any) -> str:
        await tools.propose_party("Kamal Fruit Company", "buyer", locality="Azadpur")
        await tools.propose_sale(
            farmer_query="Ramesh",
            crop="tamatar",
            buyer_query="Kamal",
            quantity="5",
            unit="crate",
            rate_rupees="300",
            payment_mode="credit",
        )
        return "ok"

    receipt = await send_text(owner, "Ramesh ka tamatar paanch crate teen sau Kamal ko udhaar", "req-resume-001")
    await drain(app, fakes(interpreter=FakeInterpreter(script)))
    st = await status(owner, receipt)
    assert st["stage"] == "clarification" and st["clarification"]["missing_fields"] == ["confirm_new_buyer"]
    assert len(st["draft_ids"]) == 1
    party_draft = (await owner.get(f"/api/drafts/{st['draft_ids'][0]}")).json()
    assert party_draft["kind"] == "party_create"
    assert superuser_sql("SELECT count(*) FROM draft WHERE kind = 'sale'") == [(0,)]
    r = await owner.confirm(party_draft)
    assert r.status_code == 200, r.text
    party_id = r.json()["receipt"]["result"]["party"]["id"]
    await drain(app, fakes())
    st = await status(owner, receipt)
    assert len(st["draft_ids"]) == 2
    sale = (await owner.get(f"/api/drafts/{st['draft_ids'][1]}")).json()
    assert sale["kind"] == "sale" and sale["payload"]["buyer_id"] == party_id
    assert (sale["payload"]["quantity"], sale["payload"]["rate_rupees"]) == ("5", "300.00")
    assert sale["status"] == "awaiting_confirmation" and sale["receipt"] is None
    events = (await owner.get(f"/api/conversations/{receipt['conversation_id']}/events")).json()["items"]
    assert any(e["kind"] == "draft" and e["body"].get("resumed") for e in events)
    assert superuser_sql("SELECT state FROM voice_pending_sale") == [("drafted",)]
    await drain(app, fakes())
    assert superuser_sql("SELECT count(*) FROM draft WHERE kind = 'sale'") == [(1,)]


async def test_repeated_wording_asks_before_another_sale(owner: ApiClient, app: Any, market: dict) -> None:
    interp = FakeInterpreter()
    await first_draft(owner, app, interp, GOLDEN_TEXT, "req-repeat-001")
    again = await send_text(owner, GOLDEN_TEXT.upper(), "req-repeat-002")
    await drain(app, fakes(interpreter=interp))
    st = await status(owner, again)
    assert st["stage"] == "clarification" and st["clarification"]["reason"] == "possible_duplicate"
    assert "another sale" in st["clarification"]["question"] and st["draft_ids"] == []
    assert len(interp.turns) == 1
    yes = await send_text(owner, "haan, ek aur", "req-repeat-003")
    await drain(app, fakes(interpreter=interp))
    st = await status(owner, yes)
    assert st["stage"] == "drafted" and len(st["draft_ids"]) == 1
    assert interp.turns[-1].text == GOLDEN_TEXT.upper()
    assert superuser_sql("SELECT count(*) FROM draft WHERE kind = 'sale'") == [(2,)]


def _sarvam(status_code: int | None, body: Any = None) -> SarvamSpeechToText:
    def handler(request: httpx.Request) -> httpx.Response:
        if status_code is None:
            raise httpx.ReadTimeout("timeout", request=request)
        return httpx.Response(status_code, json=body or {"detail": "x"})

    return SarvamSpeechToText("fake-key", transport=httpx.MockTransport(handler))


@pytest.mark.parametrize(
    ("code", "retryable", "error_code"),
    [
        (401, False, "provider_unavailable"),
        (402, False, "provider_unavailable"),
        (403, False, "provider_unavailable"),
        (400, False, "audio_rejected"),
        (422, False, "audio_rejected"),
        (429, True, "provider_unavailable"),
        (503, True, "provider_unavailable"),
        (None, True, "provider_unavailable"),
    ],
)
async def test_sarvam_status_mapping(code: int | None, retryable: bool, error_code: str) -> None:
    with pytest.raises(ProviderError) as info:
        await _sarvam(code).transcribe(b"RIFF")
    assert info.value.retryable is retryable and info.value.code == error_code
    if code in (401, 402, 403):
        assert "credentials/credits" in str(info.value)


async def test_sarvam_success_parses_contract() -> None:
    body = {"request_id": "r-1", "transcript": " रमेश ", "language_code": "hi-IN", "language_probability": 0.9}
    tr = await _sarvam(200, body).transcribe(b"RIFF")
    assert (tr.text, tr.request_id, tr.language_code, tr.language_probability) == ("रमेश", "r-1", "hi-IN", 0.9)


async def test_credentials_problem_fails_visibly_with_actionable_reason(owner: ApiClient, app: Any) -> None:
    receipt = (
        await post_audio(
            owner, (FIXTURES / "golden_hi_tts.wav").read_bytes(), "req-cred-0001", content_type="audio/wav"
        )
    ).json()
    stt = FakeSpeechToText(
        errors=[
            ProviderError(
                "sarvam",
                "Speech provider credentials/credits problem (401).",
                retryable=False,
                status=401,
                code="provider_unavailable",
            )
        ]
    )
    await drain(app, fakes(stt=stt))
    st = await status(owner, receipt)
    assert (st["stage"], st["error"]["code"]) == ("failed", "provider_unavailable")
    assert "credentials/credits" in st["error"]["message"] and st["transcript"] is None


async def test_empty_transcript_asks_to_record_again(owner: ApiClient, app: Any) -> None:
    receipt = (
        await post_audio(
            owner, (FIXTURES / "golden_hi_tts.wav").read_bytes(), "req-empty-0001", content_type="audio/wav"
        )
    ).json()
    interp = FakeInterpreter()
    await drain(app, fakes(stt=FakeSpeechToText(text="  "), interpreter=interp))
    st = await status(owner, receipt)
    assert st["stage"] == "clarification" and st["clarification"]["reason"] == "empty_transcript"
    assert "record it again" in st["reply"] and interp.turns == [] and st["draft_ids"] == []


async def test_several_trades_make_one_draft_each_none_confirmed(owner: ApiClient, app: Any, market: dict) -> None:
    async def script(turn: Any, tools: Any) -> str:
        for qty, rate in (("2", "300"), ("3", "320")):
            await tools.propose_sale(
                farmer_query="Ramesh",
                crop="tamatar",
                buyer_query="Salim",
                quantity=qty,
                unit="crate",
                rate_rupees=rate,
                payment_mode="credit",
            )
        return "ok"

    receipt = await send_text(owner, "do sale", "req-multi-0001")
    await drain(app, fakes(interpreter=FakeInterpreter(script)))
    st = await status(owner, receipt)
    assert st["stage"] == "drafted" and len(st["draft_ids"]) == 2 and "2 drafts ready" in st["reply"]
    for d in st["draft_ids"]:
        draft = (await owner.get(f"/api/drafts/{d}")).json()
        assert draft["status"] == "awaiting_confirmation" and draft["receipt"] is None
    assert superuser_sql("SELECT count(*) FROM confirmation_receipt WHERE kind = 'sale'") == [(0,)]


async def test_crash_after_transcription_resumes_without_new_stt_call(owner: ApiClient, app: Any, market: dict) -> None:
    receipt = (await post_audio(owner, (FIXTURES / "golden_hi_tts.webm").read_bytes(), "req-crash-0001")).json()
    stt = FakeSpeechToText()

    class CrashOnce(FakeInterpreter):
        crashed = False

        async def interpret(self, turn: Any, tools: Any) -> Any:
            if not CrashOnce.crashed:
                CrashOnce.crashed = True
                raise RuntimeError("worker died mid-turn")
            return await super().interpret(turn, tools)

    providers = fakes(stt=stt, interpreter=CrashOnce())
    await drain(app, providers)
    st = await status(owner, receipt)
    assert st["stage"] == "transcribed" and st["transcript"]["text"] == GOLDEN_TEXT
    superuser_sql("UPDATE job SET next_attempt_at = now() WHERE id = %s", (receipt["job_id"],))
    await drain(app, providers)
    st = await status(owner, receipt)
    assert st["stage"] == "drafted" and stt.calls == 1
    assert superuser_sql("SELECT count(*) FROM transcript") == [(1,)]


async def test_stt_5xx_retries_then_succeeds_and_exhaustion_fails(owner: ApiClient, app: Any, market: dict) -> None:
    wav = (FIXTURES / "golden_hi_tts.wav").read_bytes()
    ok = (await post_audio(owner, wav, "req-stt5xx-001", content_type="audio/wav")).json()
    stt = FakeSpeechToText(errors=[ProviderError("sarvam", "Speech service busy (503).", retryable=True, status=503)])
    await drain(app, fakes(stt=stt))
    st = await status(owner, ok)
    assert (st["stage"], st["state"], st["transcript"]) == ("media_ready", "retry_scheduled", None)
    superuser_sql("UPDATE job SET next_attempt_at = now() WHERE id = %s", (ok["job_id"],))
    await drain(app, fakes(stt=stt))
    assert (await status(owner, ok))["stage"] == "drafted"

    dead = (await post_audio(owner, wav + b"\0\0", "req-stt5xx-002", content_type="audio/wav")).json()
    superuser_sql("UPDATE job SET max_attempts = 1 WHERE id = %s", (dead["job_id"],))
    timeout = ProviderError("sarvam", "Speech service timed out.", retryable=True)
    await drain(app, fakes(stt=FakeSpeechToText(errors=[timeout])))
    st = await status(owner, dead)
    assert (st["stage"], st["error"]["code"], st["transcript"], st["draft_ids"]) == (
        "failed",
        "provider_unavailable",
        None,
        [],
    )
