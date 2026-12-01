#!/usr/bin/env bash
# Foreground API process. Use this directly for debugging or from systemd;
# scripts/server/orapulse.sh wraps it for nohup-based process management.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BACKEND="$ROOT/backend"

cd "$BACKEND"

if [[ ! -x .venv/bin/uvicorn ]]; then
    echo "Backend virtual environment is missing. Provision backend/.venv on the server, then run scripts/server/setup.sh to verify it." >&2
    exit 1
fi

settings_output="$(.venv/bin/python - <<'PY'
from orapulse.core.config import get_settings

settings = get_settings()
print(settings.api_host, settings.api_port)
PY
)"
read -r API_HOST API_PORT <<<"$settings_output"

# Start uvicorn explicitly so environment=development never enables the auto-reloader
# on a deployment host. ORAPULSE_API_HOST/ORAPULSE_API_PORT still come from Settings.
exec .venv/bin/uvicorn orapulse.main:app --host "$API_HOST" --port "$API_PORT"
