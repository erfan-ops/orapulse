#!/usr/bin/env bash
# Foreground collector process (separate from the API, as required by the architecture).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BACKEND="$ROOT/backend"

cd "$BACKEND"

if [[ ! -x .venv/bin/orapulse-collector ]]; then
    echo "Backend virtual environment is missing. Provision backend/.venv on the server, then run scripts/server/setup.sh to verify it." >&2
    exit 1
fi

exec .venv/bin/orapulse-collector
