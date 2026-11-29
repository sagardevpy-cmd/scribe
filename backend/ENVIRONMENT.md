# Backend environment variables

Read by `app/config.py` (pydantic-settings, case-insensitive, no `.env` file is loaded by the app itself). Every
variable has a safe local default, so the API, worker and migrator start with no `.env`. In `APP_ENV=production`
the app refuses to start unless `APP_SECRET` is set to a non-default value of at least 32 characters.

| Variable | Default | Used for |
|---|---|---|
| `APP_ENV` | `development` | `development`, `test` or `production`. Production enables Secure cookies, disables the `log` SMS adapter and requires `APP_SECRET`. `test` is the only mode where `SMS_OTP_PROVIDER=test` works. |
| `APP_BASE_URL` | `http://localhost:8000` | Allowed `Origin` for mutating requests (the request's own Host is also allowed) and invite links. |
| `APP_SECRET` | `dev-insecure-app-secret-change-me` | Keys rate-limit hashes and, when `OTP_HMAC_SECRET` is unset, derives the OTP HMAC key. Required in production. |
| `DATABASE_URL` | `postgresql://scribe_app:scribe_app_dev@localhost:5432/scribe` | Runtime connection for app and worker. Must be the non-owner `scribe_app` role. Compose should point the host at `db`. |
| `DATABASE_MIGRATION_URL` | `postgresql://scribe_owner:scribe_owner_dev@localhost:5432/scribe` | `python -m app.migrate` only (schema owner). |
| `APP_DB_ROLE` | `scribe_app` | Role that `app.migrate` grants DML to after upgrading. |
| `DB_POOL_SIZE` | `5` | API connection pool size (overflow equals pool size). |
| `ARTIFACT_ROOT` | `/data/artifacts` | Private local artifact store (`<root>/<workspace_id>/<uuid>`); shared volume for app and worker. |
| `FRONTEND_DIST` | `/app/frontend_dist` | Built SPA served at `/` with history fallback when the directory exists. `/api/**` and `/webhooks/**` never fall back. |
| `TRUST_PROXY_HEADERS` | `false` | When `true`, the first `X-Forwarded-For` address is used for per-IP limits. Enable only behind a trusted proxy. |
| `LOG_LEVEL` | `INFO` | Python logging level. |
| `SMS_OTP_PROVIDER` | *(empty)* | Empty = phone login unavailable (503 `provider_unavailable`). `twilio` = Twilio Verify (needs the three `TWILIO_*` values). `log` = random code written to the server log at WARNING as `DEV OTP`, ignored in production. `test` = in-memory adapter, only when `APP_ENV=test`. There is never a fixed code. |
| `OTP_HMAC_SECRET` | *(derived from `APP_SECRET`)* | HMAC key for stored OTP digests (`log`/`test` adapters). |
| `TWILIO_ACCOUNT_SID` | *(empty)* | Twilio Verify account SID. |
| `TWILIO_AUTH_TOKEN` | *(empty)* | Twilio auth token (secret). |
| `TWILIO_VERIFY_SERVICE_SID` | *(empty)* | Twilio Verify service SID (`VA...`). |
| `OTP_PHONE_HOURLY_LIMIT` | `5` | OTP requests per phone per rolling hour. |
| `OTP_IP_HOURLY_LIMIT` | `20` | OTP requests per client IP per rolling hour. |
| `SAMPLE_SESSION_RATE_LIMIT_PER_HOUR` | `20` | Sample sessions per client IP per rolling hour (must be > 0). E2E runs may raise it. The older name `SAMPLE_IP_HOURLY_LIMIT` is still accepted; if both are set, this one wins. |
| `VOICE_AUTO_RECORD` | `true` | D41: complete, unambiguous voice/typed drafts are confirmed server-side through the shared confirm controller (deterministic idempotency key `auto:<draft>:<revision>`). Incomplete or ambiguous notes get a question instead. Party merge always needs an explicit tap; day close auto-confirms only without blockers. `false` leaves every draft as a card to confirm. |
| `SESSION_TTL_DAYS` | `30` | Web session lifetime. |
| `GEMINI_API_KEY` | *(empty)* | Slice 1: only feeds `/api/config` `providers.model.configured`. |
| `SARVAM_API_KEY` | *(empty)* | Slice 1: only feeds `providers.speech.configured`. |
| `WHATSAPP_ENABLED` | `false` | D39 master switch for the WhatsApp channel. While `false`, credentials are ignored: `/api/config` reports `providers.whatsapp = {enabled: false, configured: false}`; `GET`/`POST /webhooks/whatsapp`, `POST /api/link-challenges`, `GET /api/channel-identities` and `POST /api/channel-identities/whatsapp/unlink` return 404 (webhooks `not_found`, the signed-in routes `whatsapp_disabled`); document delivery drafts stay blocked with `blocked_reason: whatsapp_disabled` and write no outbox row; the worker marks any leftover outbox row `disabled` and never sends it; `/api/preferences` returns `whatsapp_available: false`, reports `notify_whatsapp: false` and ignores changes to it. Set `true` only once the WhatsApp Business Account exists. |
| `WHATSAPP_ACCESS_TOKEN` | *(empty)* | With `WHATSAPP_PHONE_NUMBER_ID` and `WHATSAPP_ENABLED=true`, feeds `providers.whatsapp.configured` and outbound sends. |
| `WHATSAPP_PHONE_NUMBER_ID` | *(empty)* | As above. |
| `WHATSAPP_APP_SECRET` | *(empty)* | Placeholder for slice 4 webhook signatures. |
| `WHATSAPP_VERIFY_TOKEN` | *(empty)* | Placeholder for slice 4 webhook verification. |
| `WORKER_HEARTBEAT_SECONDS` | `10` | Worker heartbeat interval. `/api/ready` reports the worker unhealthy after 30 s without a beat. |
| `WORKER_POLL_SECONDS` | `1` | Idle poll interval of the job loop. |
| `ARTIFACT_BACKEND` | `local` | `local` = files under `ARTIFACT_ROOT`. `postgres` = bytes in the RLS-scoped `artifact_blob` table (max 16 MB each), for hosts without a durable disk (D35). |
| `RUN_WORKER_IN_PROCESS` | `false` | `true` runs the same durable worker loop as a task inside the API process (start on app startup, stop cleanly on shutdown). For single-service hosts. Do not combine with a separate worker unless you want two workers (safe: jobs are leased with SKIP LOCKED). |
| `RUN_MIGRATIONS_ON_START` | `false` | Read by the image start command (`python -m app.release.serve`): runs `app.migrate` before uvicorn and exits if it fails. |
| `PORT` | `8000` | Listen port used by the image start command (Render sets it). |
| `RENDER_EXTERNAL_URL` | *(unset)* | Set by Render. Used as `APP_BASE_URL` only when `APP_BASE_URL` is not set. |

Test-only (read by `tests/`, not the app): `TEST_DATABASE_URL` (superuser), `TEST_DATABASE_MIGRATION_URL`
(`scribe_owner`), `TEST_DATABASE_URL_APP` (`scribe_app`) — printed by `scripts/test-db.sh url`; and the opt-in live
SMS check `LIVE_SMS_TEST_PHONE` together with the three `TWILIO_*` values.

## Database roles

`db/init/00-roles.sql` creates `scribe_owner` and `scribe_app` with development-only passwords and the `scribe`
database, for the Compose `db` service and `scripts/test-db.sh`. Production must create equivalent roles
(LOGIN, NOSUPERUSER, NOBYPASSRLS; `scribe_app` owning nothing) with secret passwords and pass them through
`DATABASE_URL` / `DATABASE_MIGRATION_URL`.

## Entry points

- API: `python -m app.release.serve` (image default; uvicorn on `$PORT` or 8000, optional migrations first) or `uvicorn app.main:app --host 0.0.0.0 --port 8000`
- Worker: `python -m app.worker` (SIGTERM/SIGINT stop it cleanly after the current job)
- Migrations + grants: `python -m app.migrate` (advisory-locked, idempotent; exit code 0 on success)

Install with `uv sync --frozen --no-dev` from `backend/`; the migrations ship inside the `app` package.

## Complete variable list (generated from app/config.py)

Empty values are ignored (the default applies), so a copied `.env.example` with blank lines does not override defaults. Regenerate this table from `Settings.model_fields` when settings change.

| Variable | Default |
|---|---|
| `APP_ENV` | `development` |
| `APP_BASE_URL / RENDER_EXTERNAL_URL` | `http://localhost:8000` |
| `APP_SECRET` | `(development placeholder; required in production)` |
| `DATABASE_URL` | `(local compose default)` |
| `DATABASE_MIGRATION_URL` | `(local compose default)` |
| `APP_DB_ROLE` | `scribe_app` |
| `DB_POOL_SIZE` | `5` |
| `ARTIFACT_ROOT` | `/data/artifacts` |
| `ARTIFACT_BACKEND` | `local` |
| `RUN_WORKER_IN_PROCESS` | `False` |
| `FRONTEND_DIST` | `/app/frontend_dist` |
| `TRUST_PROXY_HEADERS` | `False` |
| `TRUSTED_PROXY_HOPS` | `1` |
| `LOG_LEVEL` | `INFO` |
| `SMS_OTP_PROVIDER` | `(empty)` |
| `OTP_HMAC_SECRET` | `(empty)` |
| `TWILIO_ACCOUNT_SID` | `(empty)` |
| `TWILIO_AUTH_TOKEN` | `(development placeholder; required in production)` |
| `TWILIO_VERIFY_SERVICE_SID` | `(empty)` |
| `OTP_PHONE_HOURLY_LIMIT` | `5` |
| `OTP_IP_HOURLY_LIMIT` | `20` |
| `SAMPLE_SESSION_RATE_LIMIT_PER_HOUR / SAMPLE_IP_HOURLY_LIMIT` | `20` |
| `SESSION_TTL_DAYS` | `30` |
| `GEMINI_API_KEY` | `(development placeholder; required in production)` |
| `SARVAM_API_KEY` | `(development placeholder; required in production)` |
| `SARVAM_STT_MODEL` | `saaras:v4` |
| `SARVAM_TIMEOUT_SECONDS` | `30.0` |
| `GEMINI_MODEL` | `gemini-3.8-flash` |
| `GEMINI_THINKING_LEVEL` | `low` (Gemini 3+ only: minimal, low, medium, high) |
| `GEMINI_TIMEOUT_SECONDS` | `60.0` |
| `FFMPEG_PATH` | `(empty)` |
| `WHATSAPP_ENABLED` | `False` |
| `WHATSAPP_ACCESS_TOKEN` | `(development placeholder; required in production)` |
| `WHATSAPP_PHONE_NUMBER_ID` | `(empty)` |
| `WHATSAPP_APP_SECRET` | `(development placeholder; required in production)` |
| `WHATSAPP_VERIFY_TOKEN` | `(development placeholder; required in production)` |
| `WHATSAPP_BUSINESS_ACCOUNT_ID / WHATSAPP_WABA_ID` | `(empty)` |
| `WHATSAPP_DISPLAY_NUMBER` | `(empty)` |
| `WHATSAPP_GRAPH_VERSION` | `v26.0` |
| `WHATSAPP_GRAPH_BASE_URL` | `https://graph.facebook.com` |
| `WHATSAPP_MAX_BODY_BYTES` | `262144` |
| `WHATSAPP_SEND_TIMEOUT_SECONDS` | `10.0` |
| `WHATSAPP_TEMPLATE_NAME` | `(empty)` |
| `WHATSAPP_TEMPLATE_LANGUAGE` | `en` |
| `WHATSAPP_DOCUMENT_TEMPLATE_NAME` | `(empty)` |
| `WORKER_HEARTBEAT_SECONDS` | `10.0` |
| `WORKER_POLL_SECONDS` | `1.0` |
