#!/usr/bin/env bash
# Shared shell helpers for the OraPulse server scripts.
#
# Non-interactive SSH and systemd do not load the user's interactive shell profile, so
# `node` can be available in an interactive session but missing from PATH here. This
# helper checks common install locations and then asks the login/interactive shell.

orapulse_find_node() {
    local candidate shell_mode

    if [[ -n "${ORAPULSE_NODE_BIN:-}" ]]; then
        if [[ -x "$ORAPULSE_NODE_BIN" ]]; then
            printf '%s\n' "$ORAPULSE_NODE_BIN"
            return 0
        fi
        return 1
    fi

    candidate="$(command -v node 2>/dev/null || true)"
    if [[ -n "$candidate" && -x "$candidate" ]]; then
        printf '%s\n' "$candidate"
        return 0
    fi

    for candidate in \
        "$HOME/.local/bin/node" \
        "$HOME/bin/node" \
        "$HOME/.nvm/current/bin/node" \
        /usr/local/bin/node \
        /usr/bin/node; do
        if [[ -x "$candidate" ]]; then
            printf '%s\n' "$candidate"
            return 0
        fi
    done

    candidate="$(find "$HOME/.nvm/versions/node" -maxdepth 3 -type f -name node -perm -u+x 2>/dev/null | sort -V | tail -n 1)" || candidate=''
    if [[ -n "$candidate" && -x "$candidate" ]]; then
        printf '%s\n' "$candidate"
        return 0
    fi

    for shell_mode in -lc -ic; do
        candidate="$(timeout 5 bash "$shell_mode" 'command -v node' 2>/dev/null | grep '^/' | tail -n 1)" || candidate=''
        if [[ -n "$candidate" && -x "$candidate" ]]; then
            printf '%s\n' "$candidate"
            return 0
        fi
    done

    return 1
}
