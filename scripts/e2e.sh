#!/usr/bin/env bash
# Playwright browser tests against the actual built application.
#
#   scripts/e2e.sh [playwright args...]
#     Runs against E2E_BASE_URL (default http://localhost:8000), e.g. the stack
#     started with `SMS_OTP_PROVIDER=log docker compose up --build`.
#
#   E2E_STACK=1 scripts/e2e.sh [playwright args...]
#     Builds and starts a disposable compose project (SMS_OTP_PROVIDER=log, no
#     .env, scrubbed environment) on a free port, runs the tests, then removes
#     ONLY that project and its volumes.
#
# Env: E2E_BASE_URL, E2E_COMPOSE_PROJECT (for OTP lookup, default "scribe"),
#      E2E_INSTALL_BROWSERS=1 (install Playwright chromium first),
#      KEEP_E2E_STACK=1 (leave the disposable stack running).
set -euo pipefail
# shellcheck source=scripts/lib.sh
source "$(dirname "$0")/lib.sh"
require npx curl

if [ "${E2E_STACK:-0}" = "1" ]; then
  require docker rsync python3
  PROJECT="scribe-e2e-$(date +%s)-$$"
  IMAGE="tradescribe:e2e-$PROJECT"
  PORT="$(free_port "${E2E_APP_PORT:-0}")"
  WORK="$(mktemp -d "${TMPDIR:-/tmp}/scribe-e2e.XXXXXX")"
  stack() {
    isolated_compose "$WORK/src" "$PROJECT" "SCRIBE_IMAGE=$IMAGE" "APP_PORT=$PORT" \
      "SMS_OTP_PROVIDER=log" "APP_BASE_URL=http://localhost:$PORT" \
      "SAMPLE_SESSION_RATE_LIMIT_PER_HOUR=1000" "SIGNUP_IP_HOURLY_LIMIT=1000" -- "$@"
  }
  teardown() {
    local rc=$?
    if [ "$rc" -ne 0 ]; then stack logs --no-color --tail 80 >&2 || true; fi
    if [ "${KEEP_E2E_STACK:-0}" = "1" ]; then
      log "KEEP_E2E_STACK=1: project $PROJECT left running on port $PORT"
      return
    fi
    stack down -v --remove-orphans >/dev/null 2>&1 || true
    docker image rm "$IMAGE" >/dev/null 2>&1 || true
    rm -rf "$WORK"
  }
  trap teardown EXIT
  copy_clean_tree "$WORK/src"
  log "starting disposable stack $PROJECT on port $PORT"
  stack up -d --build
  export E2E_BASE_URL="http://localhost:$PORT"
  export E2E_COMPOSE_PROJECT="$PROJECT"
fi

export E2E_BASE_URL="${E2E_BASE_URL:-http://localhost:8000}"
export E2E_COMPOSE_PROJECT="${E2E_COMPOSE_PROJECT:-scribe}"
export E2E_OTP_FROM_LOG_CMD="${E2E_OTP_FROM_LOG_CMD:-$SCRIBE_ROOT/scripts/dev-otp.sh $E2E_COMPOSE_PROJECT}"

log "waiting for $E2E_BASE_URL/api/ready"
wait_http_200 "$E2E_BASE_URL/api/ready" "${E2E_READY_TIMEOUT:-240}" || die "app not ready at $E2E_BASE_URL"

cd "$SCRIBE_ROOT/frontend"
[ -d node_modules ] || npm ci --no-audit --no-fund
if [ "${E2E_INSTALL_BROWSERS:-0}" = "1" ]; then
  npx playwright install --with-deps chromium
fi
log "playwright against $E2E_BASE_URL (OTP via: $E2E_OTP_FROM_LOG_CMD)"
npx playwright test "$@"
