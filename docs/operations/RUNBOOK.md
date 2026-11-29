# TradeScribe operations runbook

Hosted route: one free Render web service (root `Dockerfile`) plus Neon PostgreSQL (D31, D33, D35). Local route:
Docker Compose with separate `migrate`, `app` and `worker` services, a local volume for artifacts and a local Postgres.

## 1. Local start, stop and reset

| Task | Command |
|---|---|
| Start (no `.env` needed) | `docker compose up --build` then open http://localhost:8000 |
| Logs | `docker compose logs -f app worker` |
| Stop, keeping data | `docker compose down` |
| Reset (destructive: deletes the local DB and artifacts) | `docker compose down -v` |
| Disposable test DB | `scripts/test-db.sh up`, `scripts/test-db.sh url`, `scripts/test-db.sh down` |
| Backend suite (Linux, same native libraries as the image) | `TEST_DB_NAME=scribe-testdb5 TEST_DB_PORT=55435 scripts/test-backend-docker.sh` |
| Same suite on the Postgres artifact backend | `ARTIFACT_BACKEND=postgres TEST_DB_NAME=... TEST_DB_PORT=... scripts/test-backend-docker.sh` |
| Full release gate | `scripts/release-gate.sh` (supports `--skip backend|ruff|frontend|fresh-start|secrets`) |

## 2. Configuring providers

Copy `.env.example` to `.env` (git-ignored) for local runs, or set the values as Render environment variables when
hosted. A missing provider shows as unavailable and never grants a bypass. Variable reference: `backend/ENVIRONMENT.md`.

- SMS OTP (D30): `SMS_OTP_PROVIDER=twilio`, plus `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` and `TWILIO_VERIFY_SERVICE_SID`.
  A trial account sends only to numbers verified on that account. The `log` provider is refused in production.
- Speech: `SARVAM_API_KEY` (and optionally `SARVAM_STT_MODEL`). Model: `GEMINI_API_KEY` (and optionally `GEMINI_MODEL`).
- WhatsApp: `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_BUSINESS_ACCOUNT_ID`, `WHATSAPP_APP_SECRET`,
  `WHATSAPP_VERIFY_TOKEN`. In the Meta app, set the webhook callback URL to `https://<host>/webhooks/whatsapp` and the
  verify token to `WHATSAPP_VERIFY_TOKEN`.

## 3. Neon roles (one-time)

Run this as the Neon project owner (`neondb_owner`) in the SQL editor, using strong generated passwords. The app never
connects as `neondb_owner`, which has BYPASSRLS. `scribe_app` must stay NOSUPERUSER/NOBYPASSRLS and own nothing.

```sql
CREATE ROLE scribe_owner LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE PASSWORD '<owner-password>';
CREATE ROLE scribe_app   LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOINHERIT PASSWORD '<app-password>';
CREATE DATABASE scribe OWNER scribe_owner;
-- then connect to database "scribe":
REVOKE ALL ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO scribe_owner;
GRANT USAGE ON SCHEMA public TO scribe_app;
-- check:
SELECT rolname, rolsuper, rolbypassrls FROM pg_roles WHERE rolname IN ('scribe_owner', 'scribe_app');
```

Connection strings use the direct endpoint, because the pooler hostname did not resolve (D33). Append `?sslmode=require`:

- `DATABASE_URL=postgresql://scribe_app:<app-password>@<endpoint>.neon.tech/scribe?sslmode=require`
- `DATABASE_MIGRATION_URL=postgresql://scribe_owner:<owner-password>@<endpoint>.neon.tech/scribe?sslmode=require`

The project in D33 already has these roles; the URLs are kept in the local `.env` as `NEON_DATABASE_URL` and
`NEON_DATABASE_MIGRATION_URL`.

## 4. Render deploy

Option A: Blueprint (recommended).
1. Push the commit you want to deploy. In the Render dashboard choose New, then Blueprint, select the repository and branch, and Render reads `render.yaml`.
2. When prompted, fill in every `sync: false` value: `DATABASE_URL`, `DATABASE_MIGRATION_URL`, `TWILIO_*`, `GEMINI_API_KEY`,
   `SARVAM_API_KEY`, `WHATSAPP_*`, and optionally `APP_BASE_URL`. Render generates `APP_SECRET` and `OTP_HMAC_SECRET`.
3. Apply. Render builds the image, starts it with `PORT` set, and the start command (`python -m app.release.serve`)
   runs `app.migrate` because `RUN_MIGRATIONS_ON_START=true`. If migrations fail, the container exits and the previous
   deploy keeps serving. Uvicorn then listens on `$PORT` and Render health-checks `/api/health`.
4. Verify with `scripts/smoke-hosted.sh https://<service>.onrender.com`. Also open `/api/ready` and confirm it reports
   `database: true`, the expected `migrations` head, and `worker.healthy: true` (the in-process worker heartbeat).

Option B: API or CLI. Create a web service with runtime Docker, plan free, health check path `/api/health`, and the env
vars from `render.yaml`, then trigger a deploy of a specific commit. Keep `autoDeploy` off so every deploy is a commit
you chose.

Settings that matter behind Render's HTTPS proxy:
- `APP_ENV=production`: cookies are Secure, the `log` OTP provider is refused, and `APP_SECRET` (32+ chars) is required.
- `TRUST_PROXY_HEADERS=true`: uvicorn honours `X-Forwarded-Proto`/`X-Forwarded-For`, so the scheme is https and per-IP limits
  use the real client address.
- CSRF: mutating `/api/**` requests need the `ts_csrf` cookie echoed in `X-CSRF-Token`, and any `Origin` must equal
  `APP_BASE_URL` or the request Host. Render forwards the public Host, so same-origin requests from the SPA pass. If
  `APP_BASE_URL` is unset, the Render-injected `RENDER_EXTERNAL_URL` is used. Set `APP_BASE_URL` explicitly for a
  custom domain.

## 5. Migrations

- `python -m app.migrate` takes a PostgreSQL advisory lock, upgrades to the single Alembic head and re-applies runtime
  grants (from `app/migrate.py` and every `app/**/grants.py`). It is idempotent and exits non-zero on failure.
- The chain must end in one head. `tests/test_release.py::test_migration_chain_has_one_head` fails if a new migration
  branches. New migrations must use `down_revision = "0006_release"`, or whatever the current head is.
- Hosted: runs at container start (`RUN_MIGRATIONS_ON_START=true`). Two starting containers serialise on the lock.
  Manual run: `DATABASE_MIGRATION_URL=... uv run python -m app.migrate` from `backend/`.

## 6. Backup and restore drill

`scripts/backup.sh` and `scripts/restore.sh` run the matching-major `postgres` client image in Docker. The host's
`pg_dump` may be older than the server. Neon runs PostgreSQL 18, so the scripts use `postgres:18-alpine` there.

Backups need a role that bypasses RLS for reads: the local `postgres` superuser, or `neondb_owner` on Neon.
`scribe_owner` is not enough. Every domain table has FORCE ROW LEVEL SECURITY, so `pg_dump` as the owner fails
with "query would be affected by row-level security policy".

```sh
# Backup: writes backups/scribe-<UTC>.dump (custom format) and .manifest.json
scripts/backup.sh --source-url "postgresql://neondb_owner:<pw>@<endpoint>.neon.tech/scribe?sslmode=require" --out backups

# Restore into an isolated, empty database, e.g. a Neon branch database or a local container with the same roles
scripts/restore.sh --backup backups/scribe-<UTC>.dump \
  --target "postgresql://postgres:postgres@127.0.0.1:55439/scribe" \
  --target-migration-url "postgresql://scribe_owner:scribe_owner_dev@127.0.0.1:55439/scribe" \
  --target-app-url "postgresql://scribe_app:scribe_app_dev@127.0.0.1:55439/scribe"
```

Restore refuses a target that matches the backup's recorded source (or `--source-url`), a target that already
contains tables, a migration URL that names a different database, and a dump whose sha256 does not match its
manifest. After `pg_restore`, it re-runs `app.migrate` for grants, then reconciles:
- Alembic heads and row counts of every table.
- Journal count, per-journal balance (debits equal credits) and total debits/credits.
- Party balances for the first 50 party/account pairs, and lot quantity sums.
- Artifact id/sha256/size list, and stored blob bytes re-hashed against the recorded sha256.
- With `--target-app-url`, that `scribe_app` sees zero rows without a workspace scope (RLS intact).

It exits 0 only when every check passes. Backups contain private business data; keep them out of the repository
(`backups/` is local) and delete them per the owner's retention policy.

With `ARTIFACT_BACKEND=local`, files are on the Compose volume and are not in the dump. Copy the volume separately
(`docker run --rm -v scribe_artifacts:/a -v "$PWD":/b alpine tar czf /b/artifacts.tgz -C /a .`). The manifest
lists every artifact's sha256 so the copy can be checked.

Drill evidence from 2026-11-29 is recorded in `docs/evidence/` when committed, and in the slice 5 report.

## 7. Rollback and roll-forward

- Application-only change (no new migration): in Render, roll back to the previous deploy. The image is immutable and
  the schema is unchanged.
- Change with a migration: a migration is additive by default. The older image keeps working against the newer schema
  only when the migration is additive (new tables or columns, widened CHECKs). Check before rolling back the image.
  Otherwise roll forward with a fix. Never run `alembic downgrade` against production without a fresh backup and a
  restore drill. `0006_release` downgrade drops `artifact_blob`, which would destroy hosted artifacts.
- Data loss or corruption: take a backup of the current state, restore the last good backup into a new Neon branch or
  database, reconcile, then repoint `DATABASE_URL`/`DATABASE_MIGRATION_URL` and redeploy.

## 8. Known limits (free tier)

- Spin-down: Render free stops the service after about 15 minutes without traffic. The next request cold-starts the
  container, which takes tens of seconds: image start, migration check, pool warm-up.
  - Queued jobs (voice processing, reminders, outbox) wait while the service sleeps and resume when it wakes.
  - A WhatsApp webhook wakes the service. Meta retries if the first delivery times out.
  - Day-close reminders can be late when nothing wakes the service.
- In-process worker: one web instance runs both the API and the job loop.
  - A long provider call shares the process with requests, but stays outside DB transactions.
  - Leases (60 s) expire after a crash, and the next start re-runs the job (handlers are idempotent).
  - On shutdown the loop gets 20 s to finish the current job, then it is cancelled.
- Postgres artifacts: each artifact is limited to 16 MB and counts against Neon's free storage (0.5 GB). Voice notes are
  capped at 30 s and PDFs are small. Migration to R2 waits for owner approval (D31).
- Ephemeral disk: nothing authoritative is written to the container filesystem when `ARTIFACT_BACKEND=postgres`.
- Single region and instance, no autoscaling. Neon free compute also suspends when idle, which adds latency on the
  first query.
- Not covered by this route: Cloudflare Containers, queues and R2 from the original plan (blocked by zero paid spend,
  D31).
