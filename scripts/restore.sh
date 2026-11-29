#!/usr/bin/env bash
# Restore a scripts/backup.sh dump into an ISOLATED, EMPTY database and reconcile it against the backup manifest.
#
#   scripts/restore.sh --backup DIR/scribe-<ts>.dump --target URL --target-migration-url URL \
#                      [--target-app-url URL] [--source-url URL]
#
#   --target                URL of the restore target as a role that bypasses RLS (local superuser / Neon owner).
#                           Passing it is the explicit confirmation of where data is written.
#   --target-migration-url  scribe_owner on the target; `python -m app.migrate` re-applies runtime grants with it.
#   --target-app-url        optional scribe_app on the target; proves RLS still hides rows without a scope.
#   --source-url            optional; refused if it names the same host:port/db as --target.
#
# Refuses when the target equals the backup's recorded source or --source-url, or already holds a schema.
# Roles scribe_owner and scribe_app must exist on the target (see docs/operations/RUNBOOK.md).
# Exit 0 only when every reconciliation check passes.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=pg-lib.sh
. "$ROOT/scripts/pg-lib.sh"

DUMP="" TGT="" TGT_MIG="" TGT_APP="" SRC=""
while [ $# -gt 0 ]; do
  case "$1" in
    --backup) DUMP=$2; shift 2 ;;
    --target) TGT=$2; shift 2 ;;
    --target-migration-url) TGT_MIG=$2; shift 2 ;;
    --target-app-url) TGT_APP=$2; shift 2 ;;
    --source-url) SRC=$2; shift 2 ;;
    -h|--help) sed -n '2,17p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
[ -n "$DUMP" ] && [ -n "$TGT" ] && [ -n "$TGT_MIG" ] || {
  echo "usage: $0 --backup FILE.dump --target URL --target-migration-url URL [--target-app-url URL] [--source-url URL]" >&2
  exit 2
}
[ -f "$DUMP" ] || { echo "backup not found: $DUMP" >&2; exit 2; }
DIR=$(cd "$(dirname "$DUMP")" && pwd); NAME=$(basename "$DUMP")
MANIFEST="$DIR/${NAME%.dump}.manifest.json"
[ -f "$MANIFEST" ] || { echo "manifest not found: $MANIFEST" >&2; exit 2; }

TFP=$(url_fingerprint "$TGT")
RECORDED=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["source"])' "$MANIFEST")
if [ "$TFP" = "$RECORDED" ] || { [ -n "$SRC" ] && [ "$TFP" = "$(url_fingerprint "$SRC")" ]; }; then
  echo "REFUSED: target $TFP is the backup source; restore only into an isolated database" >&2; exit 3
fi
[ "$(url_fingerprint "$TGT_MIG")" = "$TFP" ] || { echo "REFUSED: --target-migration-url must name the target database" >&2; exit 3; }
python3 - "$MANIFEST" "$DUMP" <<'PY' || { echo "REFUSED: dump does not match its manifest digest" >&2; exit 3; }
import hashlib, json, sys
m = json.load(open(sys.argv[1]))
sys.exit(0 if hashlib.sha256(open(sys.argv[2], "rb").read()).hexdigest() == m["dump_sha256"] else 1)
PY

IMAGE=$(pg_image_for "$TGT")
EXISTING=$(pg_in "$IMAGE" /tmp TGT_URL "$TGT" \
  'psql "$TGT_URL" -XtAc "select count(*) from pg_tables where schemaname in ('"'"'public'"'"','"'"'adk'"'"')"')
[ "$EXISTING" = "0" ] || { echo "REFUSED: target $TFP already has $EXISTING tables; use an empty database" >&2; exit 3; }

echo "== restore $NAME -> $TFP ($IMAGE)"
pg_in "$IMAGE" "$DIR" TGT_URL "$TGT" "pg_restore --exit-on-error --single-transaction --no-password -d \"\$TGT_URL\" /work/$NAME"

echo "== re-apply migrations/grants (app.migrate)"
(cd "$ROOT/backend" && DATABASE_MIGRATION_URL="$TGT_MIG" uv run --frozen python -m app.migrate)

echo "== reconcile"
pg_in "$IMAGE" "$ROOT/scripts/sql" TGT_URL "$TGT" 'psql "$TGT_URL" -X -v ON_ERROR_STOP=1 -tA -f /work/manifest.sql' \
  > "$DIR/${NAME%.dump}.restored.json"

RLS_JSON="{}"
if [ -n "$TGT_APP" ]; then
  RLS_JSON=$(pg_in "$IMAGE" /tmp APP_URL "$TGT_APP" \
    'psql "$APP_URL" -XtAc "select json_build_object('"'"'user'"'"', current_user, '"'"'bypass'"'"', (select rolbypassrls or rolsuper from pg_roles where rolname = current_user), '"'"'party'"'"', (select count(*) from party), '"'"'journal_line'"'"', (select count(*) from journal_line), '"'"'artifact_blob'"'"', (select count(*) from artifact_blob))"')
fi

python3 - "$MANIFEST" "$DIR/${NAME%.dump}.restored.json" "$RLS_JSON" <<'PY'
import json, sys
src = json.load(open(sys.argv[1])); dst = json.load(open(sys.argv[2])); rls = json.loads(sys.argv[3])
checks = []
def check(name, ok, detail=""):
    checks.append(ok); print(f"{'PASS' if ok else 'FAIL'}  {name}{('  ' + detail) if detail else ''}")
check("alembic heads", src["alembic_heads"] == dst["alembic_heads"], str(dst["alembic_heads"]))
diff = {k: (src["row_counts"].get(k), dst["row_counts"].get(k))
        for k in set(src["row_counts"]) | set(dst["row_counts"]) if src["row_counts"].get(k) != dst["row_counts"].get(k)}
check("row counts", not diff, f"{len(dst['row_counts'])} tables, {sum(dst['row_counts'].values())} rows"
      + (f" diff={diff}" if diff else ""))
check("journal count", src["journals"] == dst["journals"], str(dst["journals"]))
check("journals balanced (sum debit = sum credit per journal)", dst["journals_unbalanced"] == 0 == src["journals_unbalanced"])
check("journal totals", (src["journal_debit_paise"], src["journal_credit_paise"])
      == (dst["journal_debit_paise"], dst["journal_credit_paise"]) and dst["journal_debit_paise"] == dst["journal_credit_paise"],
      f"debit={dst['journal_debit_paise']} credit={dst['journal_credit_paise']}")
check("party balances sample", src["party_balances_sample"] == dst["party_balances_sample"],
      f"{len(dst['party_balances_sample'])} party/account balances")
check("lot quantity sums", src["lot_movement_qty_sums"] == dst["lot_movement_qty_sums"], f"{len(dst['lot_movement_qty_sums'])} lots")
check("artifact metadata + sha256", src["artifacts"] == dst["artifacts"], f"{len(dst['artifacts'])} artifacts")
check("artifact blob digests", src["artifact_blob_digests"] == dst["artifact_blob_digests"], f"{len(dst['artifact_blob_digests'])} blobs")
meta = {a["id"]: a["sha256"] for a in dst["artifacts"]}
bad = [b["id"] for b in dst["artifact_blob_digests"] if meta.get(b["id"]) != b["sha256"]]
check("restored blob bytes hash to recorded sha256", not bad, f"mismatched={bad}" if bad else "")
if rls:
    check("runtime role sees no rows without workspace scope (RLS)",
          not rls["bypass"] and rls["party"] == rls["journal_line"] == rls["artifact_blob"] == 0, json.dumps(rls))
print(f"RECONCILIATION: {'PASSED' if all(checks) else 'FAILED'} ({sum(checks)}/{len(checks)})")
sys.exit(0 if all(checks) else 1)
PY
