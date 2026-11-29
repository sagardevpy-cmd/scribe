#!/usr/bin/env bash
# Backend lint + tests against a real disposable PostgreSQL (scripts/test-db.sh).
#   scripts/test-backend.sh [pytest args...]
# Env: SKIP_LINT=1 to skip ruff; TEST_DB_DOWN=1 to remove the test DB afterwards.
set -euo pipefail
# shellcheck source=scripts/lib.sh
source "$(dirname "$0")/lib.sh"
require docker uv

"$SCRIBE_ROOT/scripts/test-db.sh" up
eval "$("$SCRIBE_ROOT/scripts/test-db.sh" url)"
export TEST_DATABASE_URL TEST_DATABASE_MIGRATION_URL TEST_DATABASE_URL_APP

if [ "${TEST_DB_DOWN:-0}" = "1" ]; then
  trap '"$SCRIBE_ROOT/scripts/test-db.sh" down' EXIT
fi

cd "$SCRIBE_ROOT/backend"
uv sync --frozen
if [ "${SKIP_LINT:-0}" != "1" ]; then
  log "ruff check / format --check"
  uv run ruff check .
  uv run ruff format --check .
fi
log "pytest"
uv run pytest -q "$@"
