"""LIVE provider checks (real Sarvam STT, real Gemini via Google ADK). Skipped unless SARVAM_API_KEY / GEMINI_API_KEY
are set. The audio fixture is synthetic macOS TTS (voice "Lekha", hi_IN) of the golden phrase, not a real microphone
recording, so it does not satisfy the real-device gate."""

from __future__ import annotations

import os
from typing import Any

import pytest

from app.voice.agent import AdkGeminiInterpreter
from app.voice.media import find_ffmpeg
from app.voice.runtime import Providers
from app.voice.sarvam import SarvamSpeechToText
from tests.conftest import APP_URL, ApiClient, superuser_sql
from tests.test_voice_intake import post_audio
from tests.test_voice_pipeline import drain, market, send_text, status  # noqa: F401
from tests.voice_fakes import FIXTURES, GOLDEN_TEXT, tone_wav


async def drain_live(app: Any, providers: Providers, rounds: int = 3) -> None:
    """Live providers can time out or return 5xx; the pipeline schedules a retry, so allow a few rounds."""
    for _ in range(rounds):
        await drain(app, providers)
        pending = superuser_sql("SELECT count(*) FROM job WHERE kind = 'voice_turn' AND state = 'pending'")[0][0]
        if not pending:
            return
        superuser_sql("UPDATE job SET next_attempt_at = now() WHERE kind = 'voice_turn' AND state = 'pending'")


SARVAM = os.environ.get("SARVAM_API_KEY", "")
GEMINI = os.environ.get("GEMINI_API_KEY", "")
needs_sarvam = pytest.mark.skipif(not SARVAM, reason="SARVAM_API_KEY not set; live Sarvam check skipped")
needs_gemini = pytest.mark.skipif(not GEMINI, reason="GEMINI_API_KEY not set; live Gemini/ADK check skipped")


@needs_sarvam
async def test_live_sarvam_transcribes_golden_clip() -> None:
    stt = SarvamSpeechToText(SARVAM)
    tr = await stt.transcribe((FIXTURES / "golden_hi_tts.wav").read_bytes())
    print(
        f"sarvam request_id={tr.request_id} model={tr.model} lang={tr.language_code} "
        f"latency_ms={tr.latency_ms} text={tr.text!r}"
    )
    assert tr.request_id and tr.language_code == "hi-IN"
    assert "रमेश" in tr.text and "340" in tr.text


@needs_sarvam
async def test_live_sarvam_tone_only_does_not_crash() -> None:
    tr = await SarvamSpeechToText(SARVAM).transcribe(tone_wav(2))
    print(f"sarvam tone request_id={tr.request_id} text={tr.text!r}")
    assert isinstance(tr.text, str)


@needs_gemini
async def test_live_adk_gemini_golden_text_proposes_sale(owner: ApiClient, app: Any, market: dict) -> None:  # noqa: F811
    interp = AdkGeminiInterpreter(GEMINI, APP_URL)
    try:
        receipt = await send_text(owner, GOLDEN_TEXT, "req-live-gem-1")
        await drain_live(app, Providers(stt=None, interpreter=interp, ffmpeg=find_ffmpeg()))
    finally:
        await interp.aclose()
    st = await status(owner, receipt)
    row = superuser_sql("SELECT interpretation FROM source_message WHERE id = %s", (receipt["source_id"],))[0][0]
    print(
        f"gemini model={row['model']} latency_ms={row['latency_ms']} tools={row['raw']['tool_calls']} "
        f"reply={row['reply']!r}"
    )
    assert st["stage"] == "drafted", st
    draft = (await owner.get(f"/api/drafts/{st['draft_ids'][0]}")).json()
    p = draft["payload"]
    assert (p["quantity"], p["rate_rupees"], p["payment_mode"]) == ("12", "340.00", "credit")
    assert p["lot_id"] == market["lot"]["id"] and p["buyer_id"] == market["buyer"]["id"]
    session_prefix = f"{owner.ws}:"
    sessions = superuser_sql(
        "SELECT user_id FROM adk.sessions WHERE app_name = 'tradescribe' AND id = %s", (receipt["conversation_id"],)
    )
    assert len(sessions) == 1 and sessions[0][0].startswith(session_prefix)


@needs_sarvam
@needs_gemini
async def test_live_audio_end_to_end_sale_draft(owner: ApiClient, app: Any, market: dict) -> None:  # noqa: F811
    interp = AdkGeminiInterpreter(GEMINI, APP_URL)
    try:
        r = await post_audio(owner, (FIXTURES / "golden_hi_tts.webm").read_bytes(), "req-live-e2e-1")
        receipt = r.json()
        await drain_live(app, Providers(stt=SarvamSpeechToText(SARVAM), interpreter=interp, ffmpeg=find_ffmpeg()))
    finally:
        await interp.aclose()
    st = await status(owner, receipt)
    tr = superuser_sql("SELECT provider_request_id, model, text_body FROM transcript")
    print(f"e2e transcript={tr} stage={st['stage']} clarification={st['clarification']}")
    assert st["transcript"]["text"] and st["stage"] == "drafted", st
    draft = (await owner.get(f"/api/drafts/{st['draft_ids'][0]}")).json()
    assert (draft["payload"]["quantity"], draft["payload"]["rate_rupees"]) == ("12", "340.00")
