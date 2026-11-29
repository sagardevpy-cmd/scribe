#!/usr/bin/env bash
# Release gate: one entry point for every pre-release check. Runs each step, keeps going after a
# failure, prints a summary and exits non-zero if any step failed. Skipped steps never count as PASS.
#
# Usage: scripts/release-gate.sh [--skip backend|ruff|frontend|fresh-start|secrets]...
# Env:   TEST_DB_NAME / TEST_DB_PORT are passed through to scripts/test-backend-docker.sh.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LOGDIR=$(mktemp -d "${TMPDIR:-/tmp}/release-gate.XXXXXX")
SKIP=" "
while [ $# -gt 0 ]; do
  case "$1" in
    --skip) SKIP+="$2 "; shift 2 ;;
    -h|--help) sed -n 2,6p "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done

NAMES=(); STATUS=(); FAILED=0
record() { NAMES+=("$1"); STATUS+=("$2"); [ "$2" = FAIL ] && FAILED=1; echo "== $1: $2"; }
skipped() { [[ "$SKIP" == *" $1 "* ]]; }

# step GROUP NAME CMD... : runs CMD with output teed to a log, records PASS/FAIL.
step() {
  local group=$1 name=$2; shift 2
  if skipped "$group"; then record "$name" SKIP; return; fi
  local logf="$LOGDIR/$(echo "$name" | tr -c 'A-Za-z0-9' '_').log"
  echo "== $name: running (log: $logf)"
  if "$@" >"$logf" 2>&1; then record "$name" PASS; else tail -30 "$logf"; record "$name" FAIL; fi
}

step backend "backend Linux suite" "$ROOT/scripts/test-backend-docker.sh"
step ruff "ruff check" sh -c "cd '$ROOT/backend' && uv run ruff check ."
step ruff "ruff format --check" sh -c "cd '$ROOT/backend' && uv run ruff format --check ."

has_script() { python3 -c "import json,sys; sys.exit(0 if '$1' in json.load(open('$ROOT/frontend/package.json')).get('scripts', {}) else 1)"; }
if ! skipped frontend && [ ! -d "$ROOT/frontend/node_modules" ]; then
  step frontend "frontend npm ci" sh -c "cd '$ROOT/frontend' && npm ci --no-audit --no-fund"
fi
for s in typecheck lint test build; do
  if skipped frontend; then record "frontend $s" SKIP
  elif has_script "$s"; then step frontend "frontend $s" sh -c "cd '$ROOT/frontend' && npm run $s"
  else echo "== frontend $s: no such npm script"; record "frontend $s" SKIP; fi
done

step fresh-start "verify fresh start (no .env)" "$ROOT/scripts/verify-fresh-start.sh"

secret_scan() {
  cd "$ROOT" || return 1
  local list="$LOGDIR/files.txt"
  if git ls-files --cached --others --exclude-standard >"$list" 2>/dev/null && [ -s "$list" ]; then
    echo "scanning $(wc -l <"$list" | tr -d ' ') git-tracked/unignored files"
  else
    find . \( -name node_modules -o -name .venv -o -name dist -o -name .git -o -name __pycache__ \) -prune \
      -o -type f -print | sed 's|^\./||' | grep -Ev '(^|/)\.env(\..*)?$' >"$list"
    grep -E '(^|/)\.env\.example$' -q "$list" || true
    echo "git unavailable; scanning $(wc -l <"$list" | tr -d ' ') files from find"
  fi
  python3 - "$list" <<'PY'
import re, sys
from pathlib import Path

PATTERNS = {
    "google_api_key": re.compile(r"AIza[0-9A-Za-z_-]{35}"),
    "twilio_account_sid": re.compile(r"\bAC[0-9a-f]{32}\b"),
    "twilio_api_key_sid": re.compile(r"\bSK[0-9a-f]{32}\b"),
    "meta_token": re.compile(r"\bEAA[0-9A-Za-z]{20,}"),
    "sk_token": re.compile(r"\bsk_[A-Za-z0-9]{20,}"),
    "private_key": re.compile(r"BEGIN [A-Z ]*PRIVATE KEY"),
}
PG_URL = re.compile(r"postgres(?:ql)?(?:\+\w+)?://([^:/@\s'\"]+):([^@\s'\"]+)@")
# Known local/dev placeholders and deliberate test fakes (e.g. "wrong" in the unreachable-DB test).
DEV_PASSWORDS = {"scribe_app_dev", "scribe_owner_dev", "postgres", "password", "pass", "secret", "wrong"}
ENV_FILE = re.compile(r"(^|/)\.env(\..+)?$")

hits = 0
for name in Path(sys.argv[1]).read_text().splitlines():
    if ENV_FILE.search(name) and not name.endswith(".env.example"):
        print(f"HIT {name}: environment file is tracked/unignored")
        hits += 1
        continue
    p = Path(name)
    if not p.is_file() or p.stat().st_size > 5_000_000:
        continue
    try:
        text = p.read_text(errors="strict")
    except (UnicodeDecodeError, OSError):
        continue
    for lineno, line in enumerate(text.splitlines(), 1):
        for kind, rx in PATTERNS.items():
            for m in rx.finditer(line):
                print(f"HIT {name}:{lineno}: {kind} {m.group(0)[:6]}***")
                hits += 1
        for m in PG_URL.finditer(line):
            pw = m.group(2)
            if pw in DEV_PASSWORDS or pw.startswith(("<", "$", "{", "*")) or pw.isupper() or "..." in pw:
                continue
            print(f"HIT {name}:{lineno}: postgres_url_password user={m.group(1)} password={pw[:2]}***")
            hits += 1
print(f"secret scan hits: {hits}")
sys.exit(1 if hits else 0)
PY
}
step secrets "secret scan" secret_scan

echo
echo "Release gate summary (logs in $LOGDIR)"
for i in "${!NAMES[@]}"; do printf '  %-4s  %s\n' "${STATUS[$i]}" "${NAMES[$i]}"; done
if [ "$FAILED" -ne 0 ]; then echo "RELEASE GATE: FAILED"; exit 1; fi
if printf '%s\n' "${STATUS[@]}" | grep -qx SKIP; then echo "RELEASE GATE: PASSED (partial: some steps skipped)"; exit 0; fi
echo "RELEASE GATE: PASSED"
