#!/usr/bin/env bash
# Foreground static frontend server for frontend/dist (default 0.0.0.0:5173).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

if [[ ! -f "$ROOT/frontend/dist/index.html" ]]; then
    echo "frontend/dist is missing. Run scripts/server/setup.sh first." >&2
    exit 1
fi

export ORAPULSE_FRONTEND_HOST="${ORAPULSE_FRONTEND_HOST:-0.0.0.0}"
export ORAPULSE_FRONTEND_PORT="${ORAPULSE_FRONTEND_PORT:-5173}"

# Allow an absolute Node path when systemd's PATH differs from an interactive shell
# (for example when Node is installed through nvm).
NODE_BIN="${ORAPULSE_NODE_BIN:-$(command -v node || true)}"
if [[ -z "$NODE_BIN" ]]; then
    echo "node was not found on PATH. Set ORAPULSE_NODE_BIN to the Node.js binary." >&2
    exit 1
fi

exec "$NODE_BIN" "$ROOT/scripts/server/serve-frontend.mjs"
