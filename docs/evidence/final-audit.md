# Final drift audits and local end-to-end verification (2026-11-29)

## Independent read-only audits
- Coverage (`a-coverage`): 100 source cases — 56 covered, 34 partial, 4 implemented-untested, 0 missing, 6 external-blocked. Four real drifts found (30 s truncation, voice could not patch/target/resume drafts, no repeated-wording check, ADK store without RLS) — all fixed, with tests.
- Contract (`a-contract`): routes, paise money, CSRF/X-Workspace-Id and draft-bypass clean; env-name and empty-env bugs, merged-balance UI and error-code gaps fixed.
- Invariants (`a-invariants`): H1 lost WhatsApp message on routing failure (durable per-message route job), H2 X-Forwarded-For spoofing of per-IP limits (hop-counted client IP, uvicorn no longer trusts forwarded headers), M1 job lease renewal, M2 idempotent drafts after crash, M3 server-template-only clarifications, L1–L4 lock order and handler placement — all fixed, with tests.

## Final local end-to-end (final image, compose project scribe-e2e, port 18090)
| Check | Result |
|---|---|
| `scripts/release-gate.sh` | 9/9 PASS (backend Linux suite, ruff check/format, frontend typecheck/lint/test/build, fresh no-.env start, secret scan) |
| Backend on a fresh DB | 335 passed, 6 skipped (live modules without keys in container) |
| Frontend unit | 100/100 |
| Browser (Playwright, mobile-360 + desktop-1280) | 68 passed |
| Live voice tests (real Sarvam saaras:v4 + Gemini gemini-2.5-flash via ADK) | 4 passed |
| `scripts/smoke-hosted.sh http://localhost:18090` | 12/12 PASS |
| Real-provider voice note (synthetic TTS clip) → draft → confirm → replay | R-0002 both times; Salim 408000 paise; stock 40 → 28 |
| Golden money flow over the API | gross 1322000, fee 79300, labour 20000, recovery 200000, net 1022700; Salim 1472000 after ₹5,000 |

## Still external / not passed
- WhatsApp: webhook registered and verified through a public tunnel with a 60-day token; inbound delivery not yet observed (WhatsApp Business Account subscription pending its id). Outbound/inbound logic covered by signed-fixture and fake-transport tests only.
- Hosted deployment (Render) pending API key; HOST-01…04 not run.
- Real microphone on real devices and the six-language real-speaker matrix: not run.

## Public website and app polish (2026-11-29)
- Public site: homepage (how it works, features, built for, languages, privacy, FAQ), Hindi/English toggle, separate /signup and /login, /privacy, /terms, /contact; no provider/service status anywhere public; no "demo" wording; sample business offered only as "Explore with sample data".
- App: shared design system, dashboard (today at a glance, needs attention, recent activity), desktop sidebar and mobile nav; signed balances shown as direction + amount, never a minus sign.
- Independent website review (`v-site`): language claims corrected to evidence (Hindi/Hinglish voice verified; five other languages "being tested"; pattis in seven), Hindi auth pages, privacy processors (Sarvam, Gemini, Twilio, Meta) and US storage disclosed; private contact email pending from the owner.
- Verification: release gate 9/9; browser suite 84 passed on the rebuilt image (mobile-360 + desktop-1280), including mocked and log-OTP sign-in flows.
