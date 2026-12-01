#!/usr/bin/env bash
# Verify the pre-provisioned server environment for an offline deployment.
# This script never installs packages and never runs uv, npm, or a frontend build.
# deploy.ps1 builds frontend/dist on the workstation and uploads it with the backend
# sources. The server only needs an existing backend/.venv and Node.js for the static
# file server.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BACKEND="$ROOT/backend"
FRONTEND="$ROOT/frontend"

# shellcheck source=lib.sh
source "$ROOT/scripts/server/lib.sh"

log() { printf '[setup] %s\n' "$*"; }
fail() {
    printf '[setup] ERROR: %s\n' "$*" >&2
    exit 1
}

log "Verifying pre-provisioned backend virtual environment"
[[ -x "$BACKEND/.venv/bin/python" ]] || fail "Missing $BACKEND/.venv/bin/python. Provision backend/.venv on the server first; this offline deployment does not run uv or download packages."
for entrypoint in uvicorn alembic orapulse-collector; do
    [[ -x "$BACKEND/.venv/bin/$entrypoint" ]] || fail "Missing $BACKEND/.venv/bin/$entrypoint. Repair backend/.venv on the server; this offline deployment does not install dependencies."
done

(
    cd "$BACKEND"
    .venv/bin/python - <<'PY'
import importlib

missing = []
for name in ("fastapi", "uvicorn", "sqlalchemy", "alembic", "orapulse"):
    try:
        importlib.import_module(name)
    except Exception as exc:
        missing.append(f"{name}: {exc}")

if missing:
    raise SystemExit("Missing or broken backend dependencies:\n  " + "\n  ".join(missing))
PY
) || fail "Backend import check failed. Repair backend/.venv on the server; this offline deployment does not download packages."

log "Backend Python: $(cd "$BACKEND" && .venv/bin/python --version 2>&1)"
[[ -f "$BACKEND/.env" ]] || log "WARNING: $BACKEND/.env is missing; the API and collector cannot start until it is configured."

log "Verifying uploaded frontend build"
[[ -f "$FRONTEND/dist/index.html" ]] || fail "Missing frontend/dist/index.html. Build the frontend on the workstation and redeploy; the server cannot run npm install/build offline."
[[ -d "$FRONTEND/dist/assets" ]] || fail "Missing frontend/dist/assets. Build the frontend on the workstation and redeploy."
asset_count="$(find "$FRONTEND/dist/assets" -maxdepth 1 -type f \( -name '*.js' -o -name '*.css' \) | wc -l)" || asset_count=0
[[ "$asset_count" -gt 0 ]] || fail "frontend/dist/assets has no built JavaScript/CSS. Build the frontend on the workstation and redeploy."

if ! NODE_BIN="$(orapulse_find_node)"; then
    fail "Node.js could not be found in PATH, common install locations, or a login shell. Set ORAPULSE_NODE_BIN to the absolute node path; the static frontend server needs node at runtime."
fi
NODE_VERSION="$("$NODE_BIN" -p 'process.versions.node')"
if [[ "$(printf '%s\n%s\n' '22.12.0' "$NODE_VERSION" | sort -V | head -n1)" != '22.12.0' ]]; then
    fail "Node.js $NODE_VERSION is too old; the OraPulse static frontend server requires >= 22.12.0."
fi
log "Node.js $NODE_VERSION ($NODE_BIN)"

chmod +x "$ROOT/scripts/server/"*.sh
log "Offline environment verification complete."
