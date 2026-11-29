#!/usr/bin/env bash
# PostgreSQL client helpers for backup.sh/restore.sh. Source it; do not execute.
# Clients run from a postgres Docker image whose major version matches the server (the host's pg_dump may be
# older than the server, which pg_dump refuses). Connection URLs travel as container env vars, not argv.
# shellcheck shell=bash

PG_PROBE_IMAGE=${PG_PROBE_IMAGE:-postgres:16.16-alpine3.24}

# Rewrites localhost URLs so a container can reach a port published on the host.
docker_url() {
  printf '%s' "$1" | sed -E 's#@(localhost|127\.0\.0\.1)([:/])#@host.docker.internal\2#'
}

# Usage: pg_in IMAGE WORKDIR VAR URL 'command'   (command runs under sh -c with $VAR set to the URL)
pg_in() {
  local image=$1 workdir=$2 var=$3 url=$4 cmd=$5
  docker run --rm -i --add-host=host.docker.internal:host-gateway -v "$workdir:/work" -w /work \
    --user "$(id -u):$(id -g)" -e "$var=$(docker_url "$url")" "$image" sh -c "$cmd"
}

# Prints the client image to use for a server URL (same major version).
pg_image_for() {
  local url=$1 num major
  num=$(pg_in "$PG_PROBE_IMAGE" /tmp PGURL_PROBE "$url" 'psql "$PGURL_PROBE" -XtAc "show server_version_num"') \
    || { echo "cannot connect to database" >&2; return 1; }
  major=$(( ${num//[^0-9]/} / 10000 ))
  if [ -n "${PG_CLIENT_IMAGE:-}" ]; then echo "$PG_CLIENT_IMAGE"
  elif [ "$major" = 16 ]; then echo "$PG_PROBE_IMAGE"
  else echo "postgres:${major}-alpine"; fi
}

# Host/port/dbname fingerprint of a URL, without credentials.
url_fingerprint() {
  python3 -c 'import sys, urllib.parse as u; p = u.urlsplit(sys.argv[1]); h = (p.hostname or "").lower(); h = "127.0.0.1" if h in ("localhost", "::1") else h; print("%s:%s%s" % (h, p.port or 5432, p.path))' "$1"
}
