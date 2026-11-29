# TradeScribe

**Live app:** https://tradescribe-4gw8.onrender.com (free hosting: the first visit after idle can take ~30–50 s to wake).

TradeScribe is a mobile-first bookkeeping app for mandi commission agents, owners working with munims, and independent produce brokers. The product is voice-only: a verified user sets up a private business, then speaks every entry (parties, arrivals, sales, collections, payouts, pattis, day close, corrections) in Hindi or Hinglish to an assistant that records complete, unambiguous notes automatically, asks a follow-up question when a note is incomplete, and lets any record be undone or corrected by voice through a reversing amendment that keeps the original. Screens are read-only views with an activity feed. Money is kept in integer paise, every business's data is isolated with PostgreSQL row-level security, and WhatsApp is an optional second channel over the same business services.

Owner: Team Dhwani.

## Quick start (no .env, no keys)

Requirements: Docker with Compose v2.

```bash
docker compose up --build
```

Open http://localhost:8000.

No `.env` file and no provider keys are needed. On first start compose builds the image, starts PostgreSQL, runs migrations once, then starts the app and the background worker.

- **Sample workspace**: "Try the sample" opens a fresh fictional business (`Sample Mandi Traders (fictional)`), clearly labelled as sample data. Sample sessions can never see or reach real records.
- **Real phone login**: needs an SMS provider. Without one, the login screen says SMS is not configured. There is no fixed or universal OTP.

Check status:

```bash
curl http://localhost:8000/api/health   # liveness
curl http://localhost:8000/api/ready    # database, migrations and worker heartbeat
docker compose ps
```

## Configuring providers

Copy the template and fill in only what you have:

```bash
cp .env.example .env
docker compose up --build
```

`.env` is git-ignored and never enters the Docker build context. Any variable can also be exported in your shell instead.

| Feature | Variables |
|---|---|
| Real SMS login (Twilio Verify) | `SMS_OTP_PROVIDER=twilio`, `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_VERIFY_SERVICE_SID`, plus `APP_SECRET`, `OTP_HMAC_SECRET` |
| Local login without an SMS account | `SMS_OTP_PROVIDER=log` (development only). The code is printed to the app log as `DEV OTP`; read it with `scripts/dev-otp.sh` |
| Speech-to-text (slice 2) | `SARVAM_API_KEY`, `SARVAM_STT_MODEL` |
| Interpretation model (slice 2) | `GEMINI_API_KEY`, `GEMINI_MODEL` |
| WhatsApp channel (slice 4) | `WHATSAPP_*` |

See `.env.example` for the full, commented catalogue. Unconfigured providers show an "unavailable" state; they never fall back to fake success.

Example, local login with a logged code:

```bash
SMS_OTP_PROVIDER=log docker compose up --build
scripts/dev-otp.sh            # prints the latest code for the default "scribe" project
```

## Development

| Task | Command |
|---|---|
| Backend deps | `cd backend && uv sync` |
| Backend lint | `cd backend && uv run ruff check . && uv run ruff format --check .` |
| Frontend deps | `cd frontend && npm ci` |
| Frontend dev server | `cd frontend && npm run dev` |
| Rebuild and restart the stack | `docker compose up --build -d` |
| Follow logs | `docker compose logs -f app worker` |
| Database shell | `docker compose exec db psql -U postgres -d scribe` |

PostgreSQL is not published to the host. The app container listens on `0.0.0.0:8000`; set `APP_PORT` to publish a different host port.

## Tests

| Suite | Command |
|---|---|
| Backend (ruff + pytest on real PostgreSQL) | `scripts/test-backend.sh` |
| Disposable test database only | `scripts/test-db.sh up` / `scripts/test-db.sh url` / `scripts/test-db.sh down` |
| Frontend (typecheck, lint, unit, build) | `scripts/test-frontend.sh` |
| Browser E2E against a running stack | `SMS_OTP_PROVIDER=log docker compose up --build -d` then `scripts/e2e.sh` |
| Browser E2E on a disposable stack | `E2E_STACK=1 scripts/e2e.sh` |
| Fresh-start check (no .env, S1-01) | `scripts/verify-fresh-start.sh` |

The test database runs as container `scribe-testdb` on `127.0.0.1:55432` with in-memory storage. `verify-fresh-start.sh` and `E2E_STACK=1` use their own uniquely named compose projects and remove only those projects; they never touch your default stack or its data.

CI (`.github/workflows/ci.yml`) runs the backend, frontend, Docker fresh-start and E2E jobs.

## Stop and reset

```bash
docker compose down        # stop; keeps the database and artifacts
```

**Data reset - destructive.** The following permanently deletes the local database and all stored artifacts (audio, PDFs) for the default project:

```bash
docker compose down -v
```

Only run it when you intend to wipe local data. It is never part of routine verification; the verification scripts use disposable projects instead.

## Deployment (Render free + Neon)

The hosted route is one free Render web service built from the root `Dockerfile`, with Neon PostgreSQL (D35).
Render free has no background worker and no durable disk, so the blueprint sets:

- `RUN_WORKER_IN_PROCESS=true`: the durable job loop runs inside the web process. Jobs live in PostgreSQL, so work
  queued while the service sleeps resumes on the next start.
- `ARTIFACT_BACKEND=postgres`: private audio and PDFs are stored in the RLS-scoped `artifact_blob` table, 16 MB max each.
- `RUN_MIGRATIONS_ON_START=true`: `python -m app.migrate` runs (advisory-locked) before uvicorn starts. The server
  listens on `$PORT`, or on 8000 when `PORT` is unset. Docker Compose behaves as before.

Steps: create the Neon roles, deploy `render.yaml` as a Blueprint, fill in the `sync: false` secrets, then run
`scripts/smoke-hosted.sh https://<service>.onrender.com`. The full procedure covers secrets, backup/restore
(`scripts/backup.sh`, `scripts/restore.sh`), rollback and the limits of the free tier. It is in
[docs/operations/RUNBOOK.md](docs/operations/RUNBOOK.md).

`scripts/release-gate.sh` runs the whole release check: the backend Linux suite, ruff, frontend
typecheck/lint/test/build, a fresh-start check and a secret scan.

## Architecture

- **One image, three roles.** The same image runs `app` (FastAPI on port 8000 serving `/api/**`, `/webhooks/**` and the built React SPA), `worker` (`python -m app.worker`: durable jobs and outbox, `FOR UPDATE SKIP LOCKED`, heartbeat) and `migrate` (`python -m app.migrate`: advisory-locked Alembic upgrade and role grants, run once before app and worker start).
- **PostgreSQL 16** with two roles: `scribe_owner` owns the schema and runs migrations; `scribe_app` is the runtime role, non-superuser and without BYPASSRLS. Every business table is scoped by `workspace_id` with forced row-level security and transaction-local scope.
- **Confirm-before-post.** Every financial or stock change is a draft with a revision, preview hash and 30-minute validity; confirmation re-checks everything in one transaction and is idempotent.
- **Artifacts** live on a private shared volume (`/data/artifacts`) locally; hosted storage is private R2.
- **Frontend**: React, Vite, TypeScript, Tailwind CSS, TanStack Query; same-origin API with cookie sessions and CSRF protection.
- **Image contents**: Python 3.13 with locked dependencies (uv), FFmpeg and Noto fonts for Devanagari, Telugu, Tamil, Bengali and Gurmukhi; runs as a non-root user.
- **Hosting**: the planned hosted route (Cloudflare, Neon, R2) is pending an owner decision; see `infra/README.md`.

## Repository layout

```
backend/        FastAPI app, worker, migrations, tests (uv, Python 3.13)
  db/init/      PostgreSQL role bootstrap used by compose and the test database
frontend/       React/Vite SPA, unit tests and Playwright E2E specs
scripts/        test, verification and developer helper scripts
infra/          hosted deployment configuration (placeholder)
docs/           plan, decisions and reference design
.github/        CI workflows
Dockerfile      multi-stage image (frontend build, locked Python deps, runtime)
docker-compose.yml  local stack: db, migrate, app, worker
.env.example    commented placeholder catalogue (no secrets)
```
