#!/usr/bin/env bash
# Foreground static frontend server for frontend/dist (default 0.0.0.0:5173).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

# shellcheck source=lib.sh
source "$ROOT/scripts/server/lib.sh"

if [[ ! -f "$ROOT/frontend/dist/index.html" ]]; then
    echo "frontend/dist is missing. Build it on the workstation and redeploy." >&2
    exit 1
fi

export ORAPULSE_FRONTEND_HOST="${ORAPULSE_FRONTEND_HOST:-0.0.0.0}"
export ORAPULSE_FRONTEND_PORT="${ORAPULSE_FRONTEND_PORT:-5173}"

# Allow an absolute Node path when systemd's or SSH's PATH differs from an interactive
# shell (for example when Node is installed through nvm).
if ! NODE_BIN="$(orapulse_find_node)"; then
    echo "node was not found in PATH, common install locations, or a login shell. Set ORAPULSE_NODE_BIN to the absolute Node.js binary." >&2
    exit 1
fi

exec "$NODE_BIN" "$ROOT/scripts/server/serve-frontend.mjs"
