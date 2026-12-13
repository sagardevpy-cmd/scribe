# TradeScribe

![TradeScribe: voice-first mandi bookkeeping](tradescribe.png)

**Live app:** https://tradescribe-ohio.onrender.com (free hosting: the first visit after idle can take ~30–50 s to wake). It runs in Render Ohio, next to the Neon database (us-east-2); keep the app and database in the same region.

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
- **Sign-in**: email and password (D38). Phone OTP is off unless `PHONE_OTP_ENABLED=true` with an SMS provider configured.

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
| Optional phone OTP login (off by default) | `PHONE_OTP_ENABLED=true`, `SMS_OTP_PROVIDER=twilio`, `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_VERIFY_SERVICE_SID`, `OTP_HMAC_SECRET` |
| Speech-to-text (slice 2) | `SARVAM_API_KEY`, `SARVAM_STT_MODEL` |
| Interpretation model (slice 2) | `GEMINI_API_KEY`, `GEMINI_MODEL` |
| WhatsApp channel (slice 4) | `WHATSAPP_*` |

See `.env.example` for the full, commented catalogue. Unconfigured providers show an "unavailable" state; they never fall back to fake success.

Example, local login with a logged code:

```bash
docker compose up --build     # then sign up with any email and password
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
| Browser E2E against a running stack | `docker compose up --build -d` then `scripts/e2e.sh` |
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

Diagrams: [docs/reference/architecture-diagrams.md](docs/reference/architecture-diagrams.md) (v1.4, as built).

- **One image.** FastAPI serves `/api/**` and the built React SPA. A durable worker handles jobs and the outbox (`FOR UPDATE SKIP LOCKED`, heartbeat). Locally it runs as a separate Compose `worker`. On Render it runs inside the web process (D35). Migrations are advisory-locked and run before start.
- **Voice pipeline (D40–D42).** Ingest creates a durable job, then Sarvam STT, then an agent turn (business snapshot, Gemini via Google ADK, serialised tools). Complete drafts are auto-recorded through the confirm controller. Incomplete notes get a question. A grounding check validates the amounts and record claims in each reply. Undo and corrections post reversing amendments. All other screens are read-only.
- **PostgreSQL** (16 locally, Neon in production): `scribe_owner` runs migrations. `scribe_app` is non-superuser and NOBYPASSRLS. Every business table is workspace-scoped with forced RLS. ADK sessions are in the `adk` schema.
- **Artifacts:** a private local volume, or the RLS-scoped `artifact_blob` table in Neon when hosted (`ARTIFACT_BACKEND=postgres`).
- **Auth:** email and password with cookie sessions and CSRF (D38). SMS OTP and WhatsApp are off (D39).
- **Image:** Python 3.13 (uv-locked), FFmpeg and Noto Indic fonts, running as a non-root user. Frontend: React, Vite, TypeScript, Tailwind, TanStack Query.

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
