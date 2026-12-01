#!/usr/bin/env bash
# Inspect or apply central-schema Alembic migrations on the server.
#
# Default (--check) is read-only. --apply is the explicit authorization step; back up
# the central schema and the Fernet key first, and never run as SYS.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
BACKEND="$ROOT/backend"

mode="${1:---check}"
case "$mode" in
    --check) apply=false ;;
    --apply) apply=true ;;
    -h|--help|help)
        cat <<EOF
Usage: $(basename "$0") [--check|--apply]

  --check  Show current revision and history (default, read-only).
  --apply  Run 'alembic upgrade head' and 'alembic check'.
EOF
        exit 0
        ;;
    *)
        echo "Unknown option: $mode" >&2
        exit 2
        ;;
esac

if [[ ! -x "$BACKEND/.venv/bin/alembic" ]]; then
    echo "Backend virtual environment is missing. Provision backend/.venv on the server, then run scripts/server/setup.sh to verify it." >&2
    exit 1
fi

cd "$BACKEND"

echo "== alembic current =="
.venv/bin/alembic current

echo
echo "== alembic history =="
.venv/bin/alembic history

if [[ "$apply" == "true" ]]; then
    echo
    echo "Applying pending migrations with the ORAPULSE_DATABASE_URL identity."
    echo "Stop the collector before schema changes. Back up the schema and the Fernet key."
    .venv/bin/alembic upgrade head
    .venv/bin/alembic check
    echo "Migrations applied."
else
    echo
    echo "Read-only check only. Review 'uv run alembic upgrade head --sql' and re-run with --apply."
fi
