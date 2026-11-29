#!/usr/bin/env bash
# Voice-first full mandi day E2E (D40) against a running stack.
# Usage: scripts/voice-day-e2e.sh [BASE_URL] [--audio|--audio-all] [--json out.json]
# Default BASE_URL: http://localhost:18090
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
BASE=http://localhost:18090
if [ $# -gt 0 ] && [[ "$1" != --* ]]; then BASE=$1; shift; fi
cd "$ROOT/backend"
exec uv run python -I "$ROOT/scripts/voice-day-e2e.py" --base "$BASE" "$@"
