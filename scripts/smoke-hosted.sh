#!/usr/bin/env bash
# Hosted smoke test against a running TradeScribe deployment (local or hosted).
# Usage: scripts/smoke-hosted.sh https://<host>   (default http://localhost:8000)
# Uses only the labelled fictional sample workspace; never touches real records.
set -uo pipefail
BASE=${1:-${BASE_URL:-http://localhost:8000}}
BASE=${BASE%/}
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
JAR="$WORK/cookies"
RESULTS=()
FAILED=0

pass() { RESULTS+=("PASS  $1"); echo "PASS  $1"; }
fail() { RESULTS+=("FAIL  $1"); echo "FAIL  $1${2:+ :: $2}"; FAILED=1; }

# req METHOD PATH [JSON_BODY] -> writes body to $WORK/body, echoes status code
req() {
  local method=$1 path=$2 data=${3:-}
  local args=(-sS -o "$WORK/body" -w '%{http_code}' -b "$JAR" -c "$JAR" -X "$method" --max-time 90)
  if [ "$method" != GET ]; then
    local csrf
    csrf=$(awk '$6 == "ts_csrf" {print $7}' "$JAR" 2>/dev/null | tail -1)
    args+=(-H "X-CSRF-Token: $csrf" -H "Origin: $BASE")
  fi
  [ -n "${WS:-}" ] && args+=(-H "X-Workspace-Id: $WS")
  [ -n "$data" ] && args+=(-H "Content-Type: application/json" --data "$data")
  curl "${args[@]}" "$BASE$path" 2>"$WORK/curl.err" || echo "000"
}

# json EXPR -> evaluates a Python expression with `d` bound to the last response body
json() { python3 -c "import json,sys; d=json.load(open('$WORK/body')); print($1)" 2>/dev/null; }
body() { head -c 400 "$WORK/body"; }

echo "Smoke target: $BASE"

code=$(req GET /api/health)
[ "$code" = 200 ] && pass "GET /api/health (200)" || fail "GET /api/health ($code)" "$(body)"

code=$(req GET /api/ready)
echo "      ready body: $(body)"
[ "$code" = 200 ] && pass "GET /api/ready (200)" || fail "GET /api/ready ($code)"

code=$(req GET /api/config)
if [ "$code" != 200 ]; then
  fail "GET /api/config ($code)" "$(body)"
elif grep -Eiq 'AIza[0-9A-Za-z_-]{10,}|sk_[A-Za-z0-9]{8,}|AC[0-9a-f]{32}|EAA[0-9A-Za-z]{10,}|postgres(ql)?://|password_hash|"password"[[:space:]]*:' "$WORK/body"; then
  fail "GET /api/config exposes secret-looking values"
else
  pass "GET /api/config (200, no secret-looking values)"
fi

code=$(curl -sS -o "$WORK/index" -w '%{http_code} %{content_type}' --max-time 90 "$BASE/" 2>/dev/null || echo "000 -")
if [ "${code%% *}" = 200 ] && [[ "${code#* }" == text/html* ]] && grep -qi '<div id="root"\|<!doctype html' "$WORK/index"; then
  pass "GET / main screen ($code)"
else
  fail "GET / main screen ($code)"
fi

if [ "$(awk '$6 == "ts_csrf"' "$JAR" | wc -l)" -eq 0 ]; then
  fail "CSRF cookie ts_csrf issued"
fi

code=$(curl -sS -o /dev/null -w '%{http_code}' -b "$JAR" -X POST -H "Origin: https://evil.example" \
  --max-time 30 "$BASE/api/sample/session" 2>/dev/null || echo 000)
[ "$code" = 403 ] && pass "mutation without CSRF header rejected (403)" || fail "CSRF rejection ($code)"

code=$(req POST /api/sample/session)
WS=""
if [ "$code" = 200 ]; then
  is_sample=$(json "d['user']['is_sample'] and d['memberships'][0]['is_sample']")
  WS_ID=$(json "d['memberships'][0]['workspace_id']")
  if [ "$is_sample" = True ] && [ -n "$WS_ID" ]; then
    pass "POST /api/sample/session (labelled sample workspace)"
  else
    fail "POST /api/sample/session not labelled sample" "$(body)"
  fi
else
  fail "POST /api/sample/session ($code)" "$(body)"
  WS_ID=""
fi

if [ -n "$WS_ID" ]; then
  WS=$WS_ID
  stamp=$(date +%s)
  code=$(req POST /api/parties/drafts "{\"display_name\": \"Smoke Farmer $stamp\", \"roles\": [\"farmer\"]}")
  if [ "$code" = 201 ] && [ "$(json "d['can_confirm']")" = True ]; then
    pass "POST /api/parties/drafts (201, confirmable)"
    confirm_body=$(json "json.dumps({'revision': d['revision'], 'preview_hash': d['preview_hash'], 'idempotency_key': 'smoke-party-$stamp'})")
    draft_id=$(json "d['id']")
    code=$(req POST "/api/drafts/$draft_id/confirm" "$confirm_body")
    FARMER=$(json "d['receipt']['result']['party']['id']")
    [ "$code" = 200 ] && [ -n "$FARMER" ] && pass "confirm party draft (200)" || fail "confirm party draft ($code)" "$(body)"
  else
    fail "POST /api/parties/drafts ($code)" "$(body)"; FARMER=""
  fi

  if [ -n "${FARMER:-}" ]; then
    code=$(req POST /api/lots/drafts "{\"farmer_id\": \"$FARMER\", \"crop\": \"Tomato\", \"quantity\": \"40\", \"unit\": \"crate\", \"advance_context\": {\"kind\": \"none\"}, \"transport_paise\": \"0\"}")
    if [ "$code" = 201 ]; then
      pass "POST /api/lots/drafts (201)"
      confirm_body=$(json "json.dumps({'revision': d['revision'], 'preview_hash': d['preview_hash'], 'idempotency_key': 'smoke-lot-$stamp'})")
      draft_id=$(json "d['id']")
      code=$(req POST "/api/drafts/$draft_id/confirm" "$confirm_body")
      LOT=$(json "d['receipt']['result']['lot']['id']")
      [ "$code" = 200 ] && [ -n "$LOT" ] && pass "confirm lot draft (200)" || fail "confirm lot draft ($code)" "$(body)"
      # Duplicate confirmation must return the same receipt (one economic effect).
      code2=$(req POST "/api/drafts/$draft_id/confirm" "$confirm_body")
      LOT2=$(json "d['receipt']['result']['lot']['id']")
      [ "$code2" = 200 ] && [ "$LOT2" = "$LOT" ] && pass "duplicate confirm returns same receipt" \
        || fail "duplicate confirm ($code2)" "$(body)"
    else
      fail "POST /api/lots/drafts ($code)" "$(body)"; LOT=""
    fi
    if [ -n "${LOT:-}" ]; then
      code=$(req GET "/api/lots/$LOT")
      avail=$(json "d['available_quantity']")
      [ "$code" = 200 ] && [ "$avail" = 40 ] && pass "GET /api/lots/{id} stock available_quantity=40" \
        || fail "stock read ($code, available=$avail)" "$(body)"
    fi
  fi
fi

echo
echo "Summary for $BASE"
printf '  %s\n' "${RESULTS[@]}"
if [ "$FAILED" -ne 0 ]; then echo "SMOKE FAILED"; exit 1; fi
echo "SMOKE PASSED"
