#!/usr/bin/env bash
# Optional: run OraPulse under systemd --user instead of the nohup-based orapulse.sh.
# Run this from an interactive SSH session as the deployment user.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
UNIT_SOURCE="$ROOT/scripts/server/systemd"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

command -v systemctl >/dev/null 2>&1 || {
    echo "systemctl is not available; use scripts/server/orapulse.sh instead." >&2
    exit 1
}

echo "Stopping nohup-managed OraPulse processes (if any)..."
bash "$ROOT/scripts/server/orapulse.sh" stop all || true

mkdir -p "$UNIT_DIR"
for unit in orapulse-api.service orapulse-collector.service orapulse-frontend.service; do
    sed "s|__ORAPULSE_ROOT__|$ROOT|g" "$UNIT_SOURCE/$unit" >"$UNIT_DIR/$unit"
    echo "installed $UNIT_DIR/$unit"
done

systemctl --user daemon-reload
systemctl --user enable --now \
    orapulse-api.service \
    orapulse-frontend.service \
    orapulse-collector.service

if command -v loginctl >/dev/null 2>&1; then
    linger="$(loginctl show-user "$USER" -p Linger --value 2>/dev/null || true)"
    if [[ "$linger" != "yes" ]]; then
        echo "Enabling linger so user services start without an interactive login..."
        loginctl enable-linger "$USER" || {
            echo "WARNING: could not enable linger. Run as root:" >&2
            echo "  loginctl enable-linger $USER" >&2
        }
    fi
fi

systemctl --user --no-pager status --lines=0 \
    orapulse-api.service \
    orapulse-frontend.service \
    orapulse-collector.service || true

cat <<EOF

systemd user units installed.

Useful commands:
  systemctl --user status orapulse-api orapulse-collector orapulse-frontend
  journalctl --user -u orapulse-api -f
  systemctl --user restart orapulse-api
EOF
