# Slice 5 evidence — release and deployment (in progress)

## Hosted Neon (project wild-waterfall-79026960, PostgreSQL 18.7, us-east-2)

| Check | Result |
|---|---|
| `python -m app.migrate` as scribe_owner | heads 0002_voice, 0003_accounting, 0004_documents, 0005_channels applied; grants applied |
| Runtime role | `scribe_app`: rolsuper false, rolbypassrls false |
| RLS | 49/49 public tables with workspace_id have ENABLE + FORCE RLS; unscoped `select count(*) from party` = 0 |
| App + worker against Neon (local processes) | /api/ready ready, worker heartbeat healthy |
| Golden money flow over the API on Neon | gross 1322000, fee 79300, labour 20000, recovery 200000, net 1022700; Salim 1472000 after ₹5,000 |
| Voice on Neon (synthetic TTS clip) | Sarvam saaras:v4 → Gemini/ADK sale draft 12 × ₹340 credit; confirm R-0002, replay same receipt; Salim 408000; stock 28 |

Note: the local macOS resolver intermittently failed getaddrinfo for the Neon host while dig resolved it; local runs used libpq `hostaddr` with the hostname kept for TLS/SNI. Hosted deployment resolves normally.

## Hosted deployment (Render free web service + Neon), 2026-11-29

Service `tradescribe` (Docker, region singapore, plan free) deployed from `main` (auto-deploy on push). URL: https://tradescribe-4gw8.onrender.com
Env: APP_ENV=production, generated APP_SECRET / OTP_HMAC_SECRET, Neon runtime (`scribe_app`) and migration (`scribe_owner`) URLs, RUN_MIGRATIONS_ON_START, RUN_WORKER_IN_PROCESS, ARTIFACT_BACKEND=postgres, TRUST_PROXY_HEADERS + TRUSTED_PROXY_HOPS=1, Twilio Verify, Sarvam, Gemini, WhatsApp — all as Render environment secrets (none in the repo).

| Check | Result |
|---|---|
| Neon reset + `python -m app.migrate` | head 0008_conversions; scribe_app NOBYPASSRLS; 0 rows unscoped |
| Deploy | build → live in ~4 min; `/api/ready` ready, migrations 0008_conversions, in-process worker healthy |
| `scripts/smoke-hosted.sh https://tradescribe-4gw8.onrender.com` | 12/12 PASS |
| Golden money flow over the live API | gross 1322000, fee 79300, labour 20000, recovery 200000, net 1022700; Salim 1472000 after ₹5,000 |
| Live voice (synthetic TTS clip) | Sarvam saaras:v4 hi-IN → Gemini/ADK sale draft 12 × ₹340 credit → confirm R-0002, replay same receipt; stock 40 → 28 |
| WhatsApp webhook | Meta app subscription → https://tradescribe-4gw8.onrender.com/webhooks/whatsapp, active; live verify challenge echoed |

Operational limits: free plan sleeps after ~15 min idle (first request ~30–50 s); Twilio trial sends codes only to verified numbers; WhatsApp test number replies only to registered recipients and inbound delivery still needs the WhatsApp Business Account subscription; X-Forwarded-For hop count assumed 1 for Render (verify against real traffic).
