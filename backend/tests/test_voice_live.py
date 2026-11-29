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


@pytest.fixture(autouse=True)
def _manual_confirm(request: pytest.FixtureRequest) -> None:
    """These tests exercise draft cards; D41 auto-record has its own tests (test_voice_d41.py)."""
    if "app" in request.fixturenames:
        request.getfixturevalue("app").state.settings.voice_auto_record = False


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


@needs_gemini
async def test_live_adk_gemini_users_hindi_three_farmers(owner: ApiClient, app: Any, farmer: dict) -> None:
    from tests.test_voice_d40 import USER_SENTENCE

    interp = AdkGeminiInterpreter(GEMINI, APP_URL)
    try:
        receipt = await send_text(owner, USER_SENTENCE, "req-live-d40-1")
        await drain_live(app, Providers(stt=None, interpreter=interp, ffmpeg=find_ffmpeg()))
    finally:
        await interp.aclose()
    st = await status(owner, receipt)
    row = superuser_sql("SELECT interpretation FROM source_message WHERE id = %s", (receipt["source_id"],))[0][0]
    print(f"gemini d40 tools={row['raw']['tool_calls']} reply={st['reply']!r}")
    kinds = sorted(d["kind"] for d in st["drafts"])
    parked = superuser_sql("SELECT draft_kind FROM voice_pending_sale")
    # Ramesh exists: his arrival is drafted; Vighnesh and Ganesh get party drafts with parked arrivals
    assert kinds.count("party_create") == 2 and kinds.count("lot_intake") == 1, (kinds, st["reply"])
    assert parked == [("lot_intake",), ("lot_intake",)]
    assert "could not find" not in st["reply"]


@needs_gemini
async def test_live_adk_gemini_hindi_correction_of_saved_sale(owner: ApiClient, app: Any, market: dict) -> None:  # noqa: F811
    from tests.test_voice_d40 import CORRECTION_SENTENCE, _saved_sale

    vig = await owner.create_party("Vighnesh", ["farmer"], locality="Narela")
    suresh = await owner.create_party("Suresh Traders", ["buyer"], locality="Azadpur")
    vig_lot = await owner.create_lot(vig["id"])
    target = await _saved_sale(owner, vig_lot["id"], suresh["id"], "10")
    await _saved_sale(owner, market["lot"]["id"], market["buyer"]["id"], "10")
    interp = AdkGeminiInterpreter(GEMINI, APP_URL)
    try:
        receipt = await send_text(owner, CORRECTION_SENTENCE, "req-live-corr-1")
        await drain_live(app, Providers(stt=None, interpreter=interp, ffmpeg=find_ffmpeg()))
    finally:
        await interp.aclose()
    st = await status(owner, receipt)
    row = superuser_sql("SELECT interpretation FROM source_message WHERE id = %s", (receipt["source_id"],))[0][0]
    print(f"gemini correction tools={row['raw']['tool_calls']} reply={st['reply']!r}")
    assert [d["kind"] for d in st["drafts"]] == ["amendment"], st["reply"]
    amend = (await owner.get(f"/api/drafts/{st['drafts'][0]['id']}")).json()
    assert amend["payload"]["target_id"] == target["id"]
    assert amend["payload"]["replacement"]["quantity"] == "8"


async def _live_turn(owner: ApiClient, app: Any, text: str, crid: str) -> dict:
    interp = AdkGeminiInterpreter(GEMINI, APP_URL)
    try:
        receipt = await send_text(owner, text, crid)
        await drain_live(app, Providers(stt=None, interpreter=interp, ffmpeg=find_ffmpeg()))
    finally:
        await interp.aclose()
    st = await status(owner, receipt)
    row = superuser_sql("SELECT interpretation FROM source_message WHERE id = %s", (receipt["source_id"],))[0][0]
    print(f"gemini [{text[:30]}] tools={(row or {}).get('raw', {}).get('tool_calls')} reply={st['reply']!r}")
    return st


@needs_gemini
async def test_live_three_farmers_then_sab_ka_zero_makes_all_lots_ready(
    owner: ApiClient, app: Any, farmer: dict
) -> None:
    from tests.test_voice_d40 import USER_SENTENCE

    first = await _live_turn(owner, app, USER_SENTENCE, "req-live-trans-1")
    assert first["clarification"]["missing_fields"] == ["transport_paise"], first["reply"]
    answer = await _live_turn(owner, app, "sab ka transport 0 hai", "req-live-trans-2")
    assert "answer_transport" not in answer["reply"]
    for d in first["drafts"]:
        if d["kind"] == "party_create":
            draft = (await owner.get(f"/api/drafts/{d['id']}")).json()
            assert (await owner.confirm(draft)).status_code == 200
    await drain_live(app, Providers(stt=None, interpreter=None, ffmpeg=find_ffmpeg()))
    lots = superuser_sql(
        "SELECT status, payload->>'transport_paise' FROM draft WHERE kind = 'lot_intake' ORDER BY created_at"
    )
    assert len(lots) == 3 and all(lot == ("awaiting_confirmation", "0") for lot in lots), lots


@needs_gemini
async def test_live_party_merge_by_voice(owner: ApiClient, app: Any, farmer: dict) -> None:
    dup = await owner.create_party("Ramesh Kumar", ["farmer"], locality="Baldi")
    st = await _live_turn(owner, app, "Ramesh aur Ramesh Kumar ek hi aadmi hain, merge karo", "req-live-merge-1")
    kinds = [d["kind"] for d in st["drafts"]]
    if kinds != ["party_merge"]:
        # which record to keep may be asked first; answering keeps the voice-only flow
        assert st["stage"] == "clarification", st["reply"]
        st = await _live_turn(owner, app, "Ramesh ko rakho, Ramesh Kumar ko usme merge karo", "req-live-merge-2")
        kinds = [d["kind"] for d in st["drafts"]]
    assert kinds == ["party_merge"], st["reply"]
    draft = (await owner.get(f"/api/drafts/{st['drafts'][0]['id']}")).json()
    assert {draft["payload"]["source_party_id"], draft["payload"]["target_party_id"]} == {dup["id"], farmer["id"]}


@needs_gemini
async def test_live_today_sales_after_amendment(owner: ApiClient, app: Any, market: dict) -> None:  # noqa: F811
    from tests.test_voice_d40 import _saved_sale

    first = await _saved_sale(owner, market["lot"]["id"], market["buyer"]["id"], "10")
    await _saved_sale(owner, market["lot"]["id"], market["buyer"]["id"], "5")
    r = await owner.post(
        "/api/amendments/drafts",
        {"target_id": first["id"], "action": "replace", "replacement": {"quantity": "8"}, "reason": "Weighed again"},
    )
    assert r.status_code == 201, r.text
    assert (await owner.confirm(r.json())).status_code == 200
    st = await _live_turn(owner, app, "aaj ki total bikri kitni hui?", "req-live-today-1")
    assert st["stage"] == "answered" and "3,900" in st["reply"] and "-₹" not in st["reply"], st["reply"]


@needs_gemini
@pytest.mark.parametrize("attempt", [1, 2, 3])
async def test_live_sale_to_new_buyer_is_never_lost(owner: ApiClient, app: Any, market: dict, attempt: int) -> None:  # noqa: F811
    from tests.test_voice_d40 import LOST_SALE_SENTENCE

    st = await _live_turn(owner, app, LOST_SALE_SENTENCE, f"req-live-lost-{attempt}")
    parked = superuser_sql(
        "SELECT draft_kind, sale_fields->>'quantity', sale_fields->>'rate_rupees' FROM voice_pending_sale"
    )
    assert parked == [("sale", "20", "500")], (parked, st["reply"])


@needs_gemini
@pytest.mark.parametrize("attempt", [1, 2, 3])
async def test_live_hamali_is_a_cost_payment(owner: ApiClient, app: Any, market: dict, attempt: int) -> None:  # noqa: F811
    from tests.test_voice_d40 import HAMALI_SENTENCE

    st = await _live_turn(owner, app, HAMALI_SENTENCE, f"req-live-hamali-{attempt}")
    assert [d["kind"] for d in st["drafts"]] == ["cost_payment"], st["reply"]
    draft = (await owner.get(f"/api/drafts/{st['drafts'][0]['id']}")).json()
    assert (draft["payload"]["category"], draft["payload"]["amount_paise"], draft["payload"]["mode"]) == (
        "labour",
        "20000",
        "cash",
    )


@needs_gemini
async def test_live_d41_three_farmers_recorded_without_taps(client_factory: Any, app: Any) -> None:
    from tests.conftest import CHARGES
    from tests.test_voice_d40 import USER_SENTENCE

    app.state.settings.voice_auto_record = True
    c = client_factory()
    await c.login("+919812340002")
    await c.create_workspace("Live No Transport", charges={**CHARGES, "transport": {"basis": "none"}})
    st = await _live_turn(c, app, USER_SENTENCE, "req-live-d41-1")
    counts = superuser_sql(
        "SELECT kind, count(*) FROM confirmation_receipt WHERE workspace_id = %s GROUP BY kind ORDER BY kind", (c.ws,)
    )
    assert counts == [("lot_intake", 3), ("party_create", 3)], (counts, st["reply"])
    assert st["drafts"] == [] and len(st["recorded"]) == 6


async def _d42_workspace(client_factory: Any, phone: str) -> ApiClient:
    from tests.conftest import CHARGES

    c = client_factory()
    await c.login(phone)
    await c.create_workspace("Live Agent Traders", charges={**CHARGES, "transport": {"basis": "none"}})
    return c


@needs_gemini
@pytest.mark.parametrize("attempt", [1, 2, 3])
async def test_live_d42_farhan_note(client_factory: Any, app: Any, attempt: int) -> None:
    from tests.test_voice_d42 import FARHAN_NOTE

    app.state.settings.voice_auto_record = True
    c = await _d42_workspace(client_factory, f"+91981234{attempt:04d}")
    farmer = await c.create_party("Ramesh", ["farmer"], locality="Baldi")
    await c.create_lot(farmer["id"], transport_paise=None)
    st = await _live_turn(c, app, FARHAN_NOTE, f"req-live-farhan-{attempt}")
    kinds = sorted(r["kind"] for r in st["recorded"])
    assert kinds == ["party_create", "sale", "settlement"], (kinds, st["reply"])
    sale = next(r for r in st["recorded"] if r["kind"] == "sale")
    assert (sale["quantity"], sale["rate"], sale["party"]) == ("40", "400.00", "Farhan")
    net = superuser_sql("SELECT net_paise FROM settlement WHERE workspace_id = %s", (c.ws,))[0][0]
    from app.domain.draft_kinds import rupees

    shown = rupees(int(net)).replace(".00", "")
    assert shown.replace("₹", "") in st["reply"].replace(".00", ""), (shown, st["reply"])
    assert "-₹" not in st["reply"]


@needs_gemini
@pytest.mark.parametrize("attempt", [1, 2, 3])
async def test_live_d42_aaj_ka_hisaab(owner: ApiClient, app: Any, market: dict, attempt: int) -> None:  # noqa: F811
    from tests.test_voice_d40 import _saved_sale

    app.state.settings.voice_auto_record = True
    await _saved_sale(owner, market["lot"]["id"], market["buyer"]["id"], "10")
    st = await _live_turn(owner, app, "aaj ka hisaab batao", f"req-live-hisaab-{attempt}")
    assert st["stage"] == "answered" and st["recorded"] == [], st["reply"]
    assert "3,000" in st["reply"] or "3000" in st["reply"], st["reply"]


@needs_gemini
@pytest.mark.parametrize("attempt", [1, 2, 3])
async def test_live_d42_buyer_due(owner: ApiClient, app: Any, market: dict, attempt: int) -> None:  # noqa: F811
    from tests.test_voice_d40 import _saved_sale

    app.state.settings.voice_auto_record = True
    suresh = await owner.create_party("Suresh Traders", ["buyer"], locality="Azadpur")
    await _saved_sale(owner, market["lot"]["id"], suresh["id"], "5")
    st = await _live_turn(owner, app, "Suresh se kitna lena hai?", f"req-live-due-{attempt}")
    assert st["recorded"] == [] and ("1,500" in st["reply"] or "1500" in st["reply"]), st["reply"]


@needs_gemini
@pytest.mark.parametrize("attempt", [1, 2, 3])
async def test_live_d42_ambiguous_note_asks(owner: ApiClient, app: Any, market: dict, attempt: int) -> None:  # noqa: F811
    app.state.settings.voice_auto_record = True
    await owner.create_party("Salim", ["buyer"], locality="Okhla")
    st = await _live_turn(owner, app, "Ramesh ka 10 crate Salim ko 300 rupaye udhaar", f"req-live-amb-{attempt}")
    assert st["recorded"] == [] and st["stage"] == "clarification", st["reply"]
