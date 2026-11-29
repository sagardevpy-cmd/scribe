#!/usr/bin/env bash
# Logical backup of the TradeScribe database plus a reconciliation manifest.
#
#   scripts/backup.sh --source-url URL [--out DIR]
#
# URL must be a role that bypasses RLS for reads (local: postgres superuser; Neon: the project owner role, e.g.
# neondb_owner). The schema owner scribe_owner is NOT enough: every domain table has FORCE ROW LEVEL SECURITY, so
# pg_dump would fail ("query would be affected by row-level security policy"). The app never uses this role.
#
# Writes DIR/scribe-<UTC timestamp>.dump (pg_dump custom format, includes artifact_blob bytes when
# ARTIFACT_BACKEND=postgres) and DIR/scribe-<timestamp>.manifest.json (alembic heads, row counts of every table,
# journal balance, party balance sample, lot quantity sums, artifact id/sha256 list and stored-blob digests).
# With ARTIFACT_BACKEND=local the artifact files live on the volume and must be copied separately; the manifest
# still records their sha256 values so a restored copy can be verified.
set -euo pipefail
umask 077  # dumps and manifests hold private business data
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# shellcheck source=pg-lib.sh
. "$ROOT/scripts/pg-lib.sh"

SRC=${BACKUP_SOURCE_URL:-}
OUT=${BACKUP_DIR:-$ROOT/backups}
while [ $# -gt 0 ]; do
  case "$1" in
    --source-url) SRC=$2; shift 2 ;;
    --out) OUT=$2; shift 2 ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
[ -n "$SRC" ] || { echo "usage: $0 --source-url URL [--out DIR]" >&2; exit 2; }
mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
BASE="scribe-$STAMP"
IMAGE=$(pg_image_for "$SRC")
echo "client image: $IMAGE"

pg_in "$IMAGE" "$OUT" SRC_URL "$SRC" "pg_dump \"\$SRC_URL\" --format=custom --no-password --file=/work/$BASE.dump"
chmod 600 "$OUT/$BASE.dump"
pg_in "$IMAGE" "$ROOT/scripts/sql" SRC_URL "$SRC" 'psql "$SRC_URL" -X -v ON_ERROR_STOP=1 -tA -f /work/manifest.sql' \
  > "$OUT/$BASE.raw.json"

python3 - "$OUT/$BASE.raw.json" "$OUT/$BASE.manifest.json" "$BASE.dump" "$(url_fingerprint "$SRC")" "$OUT/$BASE.dump" <<'PY'
import hashlib, json, sys
raw, out, dump_name, fp, dump_path = sys.argv[1:]
m = json.load(open(raw))
m["dump_file"] = dump_name
m["dump_sha256"] = hashlib.sha256(open(dump_path, "rb").read()).hexdigest()
m["source"] = fp
json.dump(m, open(out, "w"), indent=2, sort_keys=True)
PY
rm -f "$OUT/$BASE.raw.json"
python3 - "$OUT/$BASE.manifest.json" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))
print(f"backup: {m['dump_file']} sha256={m['dump_sha256'][:16]}...")
print(f"alembic heads: {m['alembic_heads']}  tables: {len(m['row_counts'])}  rows: {sum(m['row_counts'].values())}")
print(f"journals: {m['journals']} unbalanced: {m['journals_unbalanced']}  debit=credit: "
      f"{m['journal_debit_paise'] == m['journal_credit_paise']}  artifacts: {len(m['artifacts'])} "
      f"blobs: {len(m['artifact_blob_digests'])}")
PY
echo "manifest: $OUT/$BASE.manifest.json"
