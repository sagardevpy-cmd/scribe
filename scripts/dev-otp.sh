#!/usr/bin/env bash
# Prints the 6-digit code from the most recent "DEV OTP" line in the app
# container logs of a compose project. Only works with SMS_OTP_PROVIDER=log
# (non-production). Used by Playwright through E2E_OTP_FROM_LOG_CMD.
#
#   scripts/dev-otp.sh [compose-project] [filter]
#     compose-project  default: $COMPOSE_PROJECT_NAME or "scribe"
#     filter           optional fixed string the log line must contain
#                      (e.g. the last 4 digits of the phone or a challenge id)
set -euo pipefail
# shellcheck source=scripts/lib.sh
source "$(dirname "$0")/lib.sh"
require docker

PROJECT="${1:-${COMPOSE_PROJECT_NAME:-scribe}}"
FILTER="${2:-}"
CID="$(compose_container "$PROJECT" app)"
[ -n "$CID" ] || die "no app container found for compose project '$PROJECT'"

lines="$(docker logs "$CID" 2>&1 | grep 'DEV OTP' || true)"
if [ -n "$FILTER" ]; then
  lines="$(grep -F -- "$FILTER" <<<"$lines" || true)"
elif [ -n "${E2E_PHONE:-}" ]; then
  # Playwright sets E2E_PHONE; prefer lines carrying its last 4 digits (logs mask
  # the rest). Fall back to the latest line if the log format omits the phone.
  suffix="${E2E_PHONE: -4}"
  matched="$(grep -F -- "$suffix" <<<"$lines" || true)"
  [ -n "$matched" ] && lines="$matched"
fi
[ -n "$lines" ] || die "no DEV OTP line in app logs for project '$PROJECT' (is SMS_OTP_PROVIDER=log?)"

code="$(tail -n1 <<<"$lines" | grep -oE '(^|[^0-9])[0-9]{6}([^0-9]|$)' | tail -n1 | tr -cd '0-9')"
[ "${#code}" = 6 ] || die "could not parse a 6-digit code from the latest DEV OTP line"
printf '%s\n' "$code"
