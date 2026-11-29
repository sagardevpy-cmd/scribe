#!/usr/bin/env bash
# S1-01: fresh Docker startup with no .env and no provider keys.
#
# Copies the source tree (without any .env*) to a temp dir, builds and starts a
# uniquely named, disposable compose project with a scrubbed environment, then
# checks the main screen, health, readiness, worker and migrate state.
# Tears down ONLY its own project (including its volumes); never touches the
# default project or its data.
#
# Env: VERIFY_APP_PORT (default 8000, falls back to a free port if busy)
#      VERIFY_TIMEOUT  (seconds to wait for /api/ready after start, default 240)
#      KEEP_VERIFY=1   (leave the disposable project running for inspection)
set -euo pipefail
# shellcheck source=scripts/lib.sh
source "$(dirname "$0")/lib.sh"
require docker curl python3 rsync

PROJECT="scribe-verify-$(date +%s)-$$"
IMAGE="tradescribe:verify-$PROJECT"
PORT="$(free_port "${VERIFY_APP_PORT:-8000}")"
TIMEOUT="${VERIFY_TIMEOUT:-240}"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/scribe-verify.XXXXXX")"
BASE="http://127.0.0.1:$PORT"
EVIDENCE="$WORK/evidence"
mkdir -p "$EVIDENCE"
FAILED=0

compose() { isolated_compose "$WORK/src" "$PROJECT" "SCRIBE_IMAGE=$IMAGE" "APP_PORT=$PORT" -- "$@"; }

cleanup() {
  local rc=$?
  if [ "$rc" -ne 0 ] || [ "$FAILED" -ne 0 ]; then
    log "failure diagnostics (last 60 log lines per service):"
    compose ps -a >&2 || true
    compose logs --no-color --tail 60 >&2 || true
  fi
  if [ "${KEEP_VERIFY:-0}" = "1" ]; then
    log "KEEP_VERIFY=1: leaving project $PROJECT running at $BASE (src: $WORK/src)"
    log "remove with: docker compose -p $PROJECT -f $WORK/src/docker-compose.yml down -v --remove-orphans && docker image rm $IMAGE"
    return
  fi
  log "tearing down disposable project $PROJECT"
  compose down -v --remove-orphans >/dev/null 2>&1 || true
  docker image rm "$IMAGE" >/dev/null 2>&1 || true
  rm -rf "$WORK"
}
trap cleanup EXIT

check() { # check <description> <command...>
  local desc="$1"; shift
  if "$@"; then echo "PASS  $desc"; else echo "FAIL  $desc"; FAILED=1; fi
}

log "project=$PROJECT port=$PORT image=$IMAGE"
copy_clean_tree "$WORK/src"
if find "$WORK/src" \( -name '.env' -o -name '.env.*' \) -print | grep -q .; then
  die "a .env file was copied into the clean tree"
fi
[ -f "$WORK/src/backend/pyproject.toml" ] || die "backend/pyproject.toml not found; backend not present yet"
[ -f "$WORK/src/frontend/package.json" ] || die "frontend/package.json not found; frontend not present yet"

log "building image (no .env, scrubbed environment)"
compose build
log "starting stack"
compose up -d

log "waiting up to ${TIMEOUT}s for $BASE/api/ready"
if ! wait_http_200 "$BASE/api/ready" "$TIMEOUT"; then
  FAILED=1
  die "/api/ready never returned 200"
fi

echo "== S1-01 evidence: project $PROJECT, $BASE, no .env, no provider keys =="

root_meta="$(curl -sS -o "$EVIDENCE/index.html" -w '%{http_code} %{content_type}' "$BASE/")"
echo "GET /            -> $root_meta"
check "main screen returns 200" test "${root_meta%% *}" = "200"
check "main screen is HTML" grep -qi 'text/html' <<<"$root_meta"
check "main screen body is the SPA" grep -qi '<div id="root"' "$EVIDENCE/index.html"

deep_meta="$(curl -sS -o /dev/null -w '%{http_code} %{content_type}' "$BASE/login")"
echo "GET /login       -> $deep_meta"
check "SPA history fallback serves HTML for /login" grep -q '^200 text/html' <<<"$deep_meta"

curl -sS "$BASE/api/health" >"$EVIDENCE/health.json"
echo "GET /api/health  -> $(cat "$EVIDENCE/health.json")"
check "/api/health status ok" python3 -c 'import json,sys; assert json.load(open(sys.argv[1]))["status"]=="ok"' "$EVIDENCE/health.json"

# Readiness includes the worker heartbeat (written every 10 s).
ready_ok=0
for _ in $(seq 1 15); do
  curl -sS "$BASE/api/ready" >"$EVIDENCE/ready.json" || true
  if python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); assert d["status"]=="ready" and d["database"] and d["migrations"] and d["worker"]["healthy"]' "$EVIDENCE/ready.json" 2>/dev/null; then
    ready_ok=1; break
  fi
  sleep 2
done
echo "GET /api/ready   -> $(cat "$EVIDENCE/ready.json")"
check "/api/ready: database, migrations head and worker heartbeat healthy" test "$ready_ok" = 1

curl -sS "$BASE/api/config" >"$EVIDENCE/config.json"
echo "GET /api/config  -> $(cat "$EVIDENCE/config.json")"
check "no providers configured (SMS/speech/model/WhatsApp unavailable), samples available" python3 - "$EVIDENCE/config.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
p = d["providers"]
assert not any(p[k]["configured"] for k in ("sms", "speech", "model", "whatsapp")), p
assert d["sample_mode_available"] is True
PY

state() { docker inspect -f '{{.State.Status}} exit={{.State.ExitCode}}' "$(compose_container "$PROJECT" "$1")"; }
echo "app     container: $(state app)"
echo "worker  container: $(state worker)"
echo "migrate container: $(state migrate)"
check "app container running" grep -q '^running' <<<"$(state app)"
check "worker container running" grep -q '^running' <<<"$(state worker)"
check "migrate exited 0" test "$(state migrate)" = "exited exit=0"
app_health=starting
for _ in $(seq 1 30); do
  app_health="$(docker inspect -f '{{.State.Health.Status}}' "$(compose_container "$PROJECT" app)")"
  [ "$app_health" = starting ] || break
  sleep 2
done
check "app container healthy" test "$app_health" = healthy

uid="$(compose exec -T app id -u)"
echo "app runs as uid $uid"
check "app runs as non-root" test "$uid" != "0"
check "no .env inside the image" compose exec -T app sh -c '! find /app -name ".env*" | grep -q .'
check "ffmpeg present" compose exec -T app sh -c 'ffmpeg -hide_banner -version >/dev/null'
for lang in hi mr te ta bn pa-in; do
  check "font with $lang coverage" compose exec -T app sh -c "fc-list :lang=$lang family | grep -q ."
done

if [ "$FAILED" -ne 0 ]; then
  echo "== S1-01 RESULT: FAIL =="
  exit 1
fi
echo "== S1-01 RESULT: PASS =="
