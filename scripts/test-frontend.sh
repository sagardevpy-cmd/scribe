#!/usr/bin/env bash
# Frontend typecheck, lint, unit tests and production build.
#   scripts/test-frontend.sh
# Env: SKIP_INSTALL=1 to reuse an existing node_modules.
set -euo pipefail
# shellcheck source=scripts/lib.sh
source "$(dirname "$0")/lib.sh"
require npm

cd "$SCRIBE_ROOT/frontend"
if [ "${SKIP_INSTALL:-0}" != "1" ] || [ ! -d node_modules ]; then
  npm ci --no-audit --no-fund
fi
log "typecheck"; npm run typecheck
log "lint";      npm run lint
log "unit tests"; npm test
log "build";     npm run build
test -f dist/index.html || die "build did not produce frontend/dist/index.html"
