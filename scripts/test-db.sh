#!/usr/bin/env bash
# Disposable PostgreSQL for backend tests on 127.0.0.1:55432.
set -euo pipefail
NAME=${TEST_DB_NAME:-scribe-testdb}
PORT=${TEST_DB_PORT:-55432}
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
case "${1:-up}" in
  up)
    if ! docker ps --format '{{.Names}}' | grep -qx "$NAME"; then
      docker rm -f "$NAME" >/dev/null 2>&1 || true
      docker run -d --name "$NAME" -e POSTGRES_PASSWORD=postgres \
        -p 127.0.0.1:"$PORT":5432 \
        -v "$ROOT/backend/db/init:/docker-entrypoint-initdb.d:ro" \
        --tmpfs /var/lib/postgresql/data postgres:16.16-alpine3.24 >/dev/null
    fi
    for _ in $(seq 1 60); do
      # TCP (not socket): the init-time server is socket-only, so this waits for role bootstrap to finish.
      if docker exec "$NAME" psql -h 127.0.0.1 -U postgres -d scribe -tAc "select 1 from pg_roles where rolname = 'scribe_app'" 2>/dev/null | grep -qx 1; then echo "test db ready on 127.0.0.1:$PORT"; exit 0; fi
      sleep 1
    done
    echo "test db failed to start" >&2; docker logs "$NAME" | tail -20 >&2; exit 1 ;;
  down) docker rm -f "$NAME" >/dev/null 2>&1 || true; echo "test db removed" ;;
  url)
    echo "export TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:$PORT/scribe"
    echo "export TEST_DATABASE_MIGRATION_URL=postgresql://scribe_owner:scribe_owner_dev@127.0.0.1:$PORT/scribe"
    echo "export TEST_DATABASE_URL_APP=postgresql://scribe_app:scribe_app_dev@127.0.0.1:$PORT/scribe" ;;
  *) echo "usage: $0 up|down|url" >&2; exit 2 ;;
esac
