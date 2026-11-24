#!/usr/bin/env bash
# Install backend dependencies and build the frontend bundle on the server.
# Safe to re-run on every release. Does not start processes and does not apply migrations.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BACKEND="$ROOT/backend"
FRONTEND="$ROOT/frontend"

log() { printf '[setup] %s\n' "$*"; }
fail() {
    printf '[setup] ERROR: %s\n' "$*" >&2
    exit 1
}

command -v uv >/dev/null 2>&1 || fail "uv is not installed or not on PATH."
command -v node >/dev/null 2>&1 || fail "Node.js is not installed or not on PATH."
command -v npm >/dev/null 2>&1 || fail "npm is not installed or not on PATH."

NODE_VERSION="$(node -p 'process.versions.node')"
if [[ "$(printf '%s\n%s\n' '22.12.0' "$NODE_VERSION" | sort -V | head -n1)" != '22.12.0' ]]; then
    fail "Node.js $NODE_VERSION is too old; the OraPulse frontend requires >= 22.12.0."
fi
log "Node.js $NODE_VERSION"

[[ -f "$BACKEND/.env" ]] || log "WARNING: $BACKEND/.env is missing; the API and collector cannot start until it is configured."

log "Installing backend dependencies (uv sync --locked --no-dev)"
(
    cd "$BACKEND"
    uv sync --locked --no-dev
)

log "Installing frontend dependencies (npm ci)"
(
    cd "$FRONTEND"
    npm ci --include=dev
)

if [[ ! -f "$FRONTEND/.env.production" ]]; then
    log "WARNING: frontend/.env.production is missing; the bundle will default to http://127.0.0.1:8000."
fi

log "Building frontend (npm run build)"
(
    cd "$FRONTEND"
    npm run build
)

# The runtime is the dependency-free Node static server, so build-only dev dependencies
# do not need to stay installed on the host.
log "Pruning frontend development dependencies"
(
    cd "$FRONTEND"
    npm prune --omit=dev
)

chmod +x "$ROOT/scripts/server/"*.sh
log "Setup complete."
