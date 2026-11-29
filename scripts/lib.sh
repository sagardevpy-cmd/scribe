#!/usr/bin/env bash
# Shared helpers for scripts/*.sh. Source it; do not execute.
# shellcheck shell=bash

SCRIBE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export SCRIBE_ROOT

log() { printf '[%s] %s\n' "$(date -u +%H:%M:%S)" "$*" >&2; }
die() { log "ERROR: $*"; exit 1; }

require() {
  local cmd
  for cmd in "$@"; do
    command -v "$cmd" >/dev/null 2>&1 || die "missing required command: $cmd"
  done
}

# Prints a free TCP port on 127.0.0.1, preferring $1 when it is free.
free_port() {
  python3 - "${1:-0}" <<'PY'
import socket, sys
pref = int(sys.argv[1])
for port in ([pref] if pref else []) + [0]:
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", port))
        print(s.getsockname()[1])
        break
    except OSError:
        continue
    finally:
        s.close()
PY
}

# Copies the source tree (no .env*, no local deps or build output) into $1.
copy_clean_tree() {
  local dest="$1"
  mkdir -p "$dest"
  rsync -a --delete \
    --exclude '.git/' --exclude '.env' --exclude '.env.*' \
    --exclude 'node_modules/' --exclude '.venv/' --exclude 'dist/' \
    --exclude '__pycache__/' --exclude '.pytest_cache/' --exclude '.ruff_cache/' \
    --exclude 'test-results/' --exclude 'playwright-report/' \
    "$SCRIBE_ROOT/" "$dest/"
}

# Runs docker compose with a scrubbed environment so no provider keys or
# overrides leak in from the caller's shell. Extra VAR=value pairs may be given
# before `--`; everything after `--` is passed to docker compose.
#   isolated_compose <workdir> <project> [VAR=value ...] -- <compose args>
isolated_compose() {
  local dir="$1" project="$2"; shift 2
  local -a extra=()
  while [ "$#" -gt 0 ] && [ "$1" != "--" ]; do extra+=("$1"); shift; done
  [ "${1:-}" = "--" ] && shift
  local -a keep=("PATH=$PATH" "HOME=$HOME")
  local v
  for v in USER TMPDIR DOCKER_HOST DOCKER_CONTEXT DOCKER_CONFIG DOCKER_CERT_PATH DOCKER_TLS_VERIFY \
           DOCKER_BUILDKIT BUILDX_BUILDER XDG_RUNTIME_DIR SSH_AUTH_SOCK; do
    if [ -n "${!v:-}" ]; then keep+=("$v=${!v}"); fi
  done
  (cd "$dir" && env -i "${keep[@]}" ${extra[@]+"${extra[@]}"} \
      docker compose -p "$project" -f "$dir/docker-compose.yml" "$@")
}

# Waits until $1 returns HTTP 200 or $2 seconds elapse.
wait_http_200() {
  local url="$1" timeout="${2:-180}" start code
  start=$(date +%s)
  while :; do
    code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$url" || true)
    [ "$code" = "200" ] && return 0
    if [ $(( $(date +%s) - start )) -ge "$timeout" ]; then
      log "timed out after ${timeout}s waiting for $url (last status: ${code:-none})"
      return 1
    fi
    sleep 2
  done
}

# Prints the container id for a compose service in a project (running or exited).
compose_container() {
  docker ps -aq \
    --filter "label=com.docker.compose.project=$1" \
    --filter "label=com.docker.compose.service=$2" | head -n1
}
