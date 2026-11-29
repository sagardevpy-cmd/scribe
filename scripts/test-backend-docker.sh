#!/usr/bin/env bash
# Backend tests inside Linux with the same native PDF/audio libraries as the runtime image.
# Usage: TEST_DB_NAME=scribe-testdb TEST_DB_PORT=55432 scripts/test-backend-docker.sh [pytest args]
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PORT=${TEST_DB_PORT:-55432}
"$ROOT/scripts/test-db.sh" up >/dev/null
docker build -q -t scribe-backend-test -f "$ROOT/scripts/docker/backend-test.Dockerfile" "$ROOT/scripts/docker" >/dev/null
H=host.docker.internal
docker run --rm --add-host=host.docker.internal:host-gateway \
  -v "$ROOT/backend:/src/backend" -v scribe-test-venv:/venv \
  -e TEST_DATABASE_URL="postgresql://postgres:postgres@$H:$PORT/scribe" \
  -e TEST_DATABASE_MIGRATION_URL="postgresql://scribe_owner:scribe_owner_dev@$H:$PORT/scribe" \
  -e TEST_DATABASE_URL_APP="postgresql://scribe_app:scribe_app_dev@$H:$PORT/scribe" \
  -e ARTIFACT_BACKEND \
  scribe-backend-test sh -c 'uv sync -q --frozen && uv run pytest -q -p no:cacheprovider "$@"' sh "$@"
