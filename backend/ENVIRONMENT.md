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
| `SESSION_TTL_DAYS` | `30` | Web session lifetime. |
| `GEMINI_API_KEY` | *(empty)* | Slice 1: only feeds `/api/config` `providers.model.configured`. |
| `SARVAM_API_KEY` | *(empty)* | Slice 1: only feeds `providers.speech.configured`. |
| `WHATSAPP_ACCESS_TOKEN` | *(empty)* | Slice 1: with `WHATSAPP_PHONE_NUMBER_ID`, feeds `providers.whatsapp.configured`. |
| `WHATSAPP_PHONE_NUMBER_ID` | *(empty)* | As above. |
| `WHATSAPP_APP_SECRET` | *(empty)* | Placeholder for slice 4 webhook signatures. |
| `WHATSAPP_VERIFY_TOKEN` | *(empty)* | Placeholder for slice 4 webhook verification. |
| `WORKER_HEARTBEAT_SECONDS` | `10` | Worker heartbeat interval. `/api/ready` reports the worker unhealthy after 30 s without a beat. |
| `WORKER_POLL_SECONDS` | `1` | Idle poll interval of the job loop. |

Test-only (read by `tests/`, not the app): `TEST_DATABASE_URL` (superuser), `TEST_DATABASE_MIGRATION_URL`
(`scribe_owner`), `TEST_DATABASE_URL_APP` (`scribe_app`) — printed by `scripts/test-db.sh url`; and the opt-in live
SMS check `LIVE_SMS_TEST_PHONE` together with the three `TWILIO_*` values.

## Database roles

`db/init/00-roles.sql` creates `scribe_owner` and `scribe_app` with development-only passwords and the `scribe`
database, for the Compose `db` service and `scripts/test-db.sh`. Production must create equivalent roles
(LOGIN, NOSUPERUSER, NOBYPASSRLS; `scribe_app` owning nothing) with secret passwords and pass them through
`DATABASE_URL` / `DATABASE_MIGRATION_URL`.

## Entry points

- API: `uvicorn app.main:app --host 0.0.0.0 --port 8000`
- Worker: `python -m app.worker` (SIGTERM/SIGINT stop it cleanly after the current job)
- Migrations + grants: `python -m app.migrate` (advisory-locked, idempotent; exit code 0 on success)

Install with `uv sync --frozen --no-dev` from `backend/`; the migrations ship inside the `app` package.
