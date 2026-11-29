# Slice 1 evidence

Date: 2026-11-29. Branch: feat-scribe-system. Environment: macOS arm64, Docker 29.9.3, PostgreSQL 16.16 (local/test), Python 3.13, Node 25 (host) / 22 (image).

| Check | Command | Result |
|---|---|---|
| S1-01 fresh no-.env start | `scripts/verify-fresh-start.sh` | All checks PASS except "app container healthy", which raced the first Docker probe; script fixed to wait for the probe |
| Backend domain/API/PostgreSQL (S1-02…S1-10) | `cd backend && eval "$(../scripts/test-db.sh url)" && uv run pytest -q` | 145 passed, 1 skipped (live SMS test: credentials not passed to test env) |
| Backend lint | `uv run ruff check .` | All checks passed |
| Frontend | `npm run typecheck && npm run build` | Pass |
| Browser (S1-11, journeys 1–5) | `E2E_BASE_URL=http://localhost:8000 E2E_OTP_FROM_LOG_CMD="scripts/dev-otp.sh scribe-e2e" npx playwright test` against `docker compose -p scribe-e2e up` with `SMS_OTP_PROVIDER=log` | 16 passed (mobile-360 + desktop-1280): axe a11y, keyboard focus, no horizontal scroll at 360px, 44px targets, OTP login + explicit-charge onboarding, sample journey (ambiguity, draft leaves stock unchanged, confirm, 40 crates persists after reload) |
| Twilio Verify (provider level) | Verify API send + check to owner test phone | approved |

Isolation role: runtime `scribe_app` (NOSUPERUSER, NOBYPASSRLS, owns nothing); asserted in backend tests from pg catalogs.

Blocked / not run: in-app live SMS login through the deployed UI; Neon migrations (D33) pending; local Postgres 16 vs Neon 18 alignment pending.
