# Slice 2 live provider smoke (2026-11-29)

Environment: local uvicorn + worker (combined tree, migrations 0001a/0002/0003/0004/0005), PostgreSQL 16 test container on 127.0.0.1:55438, real GEMINI_API_KEY and SARVAM_API_KEY from .env. Sample workspace (fictional).

| Step | Input | Result |
|---|---|---|
| Text intake | "Ramesh ka tamatar, barah crate, teen sau chalees, Salim bhai, udhaar" | 202 received → job drafted/awaiting_confirmation; sale draft 12 crate × ₹340.00 = ₹4,080.00 credit to Salim Traders (B-001) on L-0001 |
| Audio intake | 5.0 s 16 kHz WAV synthesised with macOS TTS voice Lekha (hi_IN) — synthetic, not a real speaker | Sarvam saaras:v4 transcript "रमेश का टमाटर, 12 क्रेड, 340, सलीम भाई, उधार।" (hi-IN) → Gemini/ADK sale draft identical to above |
| Confirm + replay | same revision/hash/idempotency key twice | 200 R-0002 both times (one economic effect) |
| Effects | — | Salim buyer_receivable_paise 408000; lot available 40 → 28 |

Not evidence of real-speaker accuracy (LANG matrix remains NOT_RUN).

## Golden money flow over the live API (same environment)

Opening farmer advance ₹2,000 (Ramesh F-101) and buyer due ₹6,500 (Salim B-001); lot L-0001 40 crates (advance context: existing); sales 12×340, 18×330, 10×320 (all to Salim in this run); lot settlement with the opening advance explicitly selected; ₹5,000 cash collection.

| Value | Expected | Observed |
|---|---|---|
| Gross | 1322000 paise | 1322000 |
| Farmer commission 6% cumulative HALF_UP | 79300 | 79300 |
| Labour ₹5 × 40 | 20000 | 20000 |
| Advance recovery | 200000 | 200000 (blocked until advance explicitly selected) |
| Net / Ramesh farmer_payable | 1022700 | 1022700 |
| Salim due after sales | 650000 + 1322000 = 1972000 | 1972000 |
| Salim due after ₹5,000 | 1472000 | 1472000 |

## Live provider test modules (host, real keys from .env)

| Module | Result |
|---|---|
| tests/test_voice_live.py (Sarvam saaras:v4 STT, Gemini gemini-2.5-flash via google-adk 2.15.1) | 4 passed |
| tests/test_live_sms.py (Twilio Verify send to owner test phone; wrong code rejected) | 1 passed |
| tests/test_s4_whatsapp_live.py | skipped: Meta credentials not yet provided |

Authoritative full backend suite in Linux (`scripts/test-backend-docker.sh`, runtime PDF/audio libs): 250 passed, 6 skipped (live modules without keys in container).
Browser suite on the integrated stack (port 8010, compose project scribe-e2e): 44/52 passed on first full run; failures routed to owners (s2-sale duplicate validation text, assistant axe aria-prohibited-attr, s4 team revoke message), plus two load-flaky specs that passed on rerun.

## Final integration run (slices 2–4 together)

| Check | Result |
|---|---|
| Backend, Linux (`scripts/test-backend-docker.sh`) | 261 passed, 6 skipped (live modules without keys in container). One earlier full run showed 3 errors from a PostgreSQL deadlock in `test_voice_pipeline.py`; the next full run and 3 isolated repeats passed — recorded as a known intermittent test interaction |
| Backend lint | `ruff check .` and `ruff format --check .` clean |
| Frontend | typecheck, lint (0 warnings), 95/95 unit tests, build |
| Browser, integrated image (port 8010) | 56 passed, 0 failed, 0 skipped (mobile-360 + desktop-1280) |
| Fresh no-.env start (`scripts/verify-fresh-start.sh`) | 23/23 PASS incl. non-root, no .env in image, ffmpeg, fonts for hi/mr/te/ta/bn/pa |
| Browser microphone | Chromium fake device only; real-device check (S2-12) not run |
