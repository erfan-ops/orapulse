#!/usr/bin/env bash
# Start/stop/status for the OraPulse API, collector, and static frontend without root.
# PID files live in <root>/run, logs in <root>/logs.
#
# Note: if the systemd --user units are installed, manage the services with
# `systemctl --user` instead. This script and systemd do not share PID files.
#
# Usage: orapulse.sh <start|stop|restart|status> [api|collector|frontend|all ...]
# Default component: all. Default command: status.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
RUN_DIR="$ROOT/run"
LOG_DIR="$ROOT/logs"

START_SEQUENCE=(api frontend collector)
STOP_SEQUENCE=(collector frontend api)
ALL_COMPONENTS=(api collector frontend)
declare -A RUNNER=(
    [api]="run-api.sh"
    [collector]="run-collector.sh"
    [frontend]="run-frontend.sh"
)

mkdir -p "$RUN_DIR" "$LOG_DIR" || {
    echo "Cannot create $RUN_DIR and $LOG_DIR" >&2
    exit 1
}

usage() {
    cat <<EOF
Usage: $(basename "$0") <start|stop|restart|status> [components...]

Components: api, collector, frontend, all (default: all)
Examples:
  $(basename "$0") start all
  $(basename "$0") restart api frontend
  $(basename "$0") status
EOF
}

pid_file() { printf '%s/%s.pid' "$RUN_DIR" "$1"; }

read_pid() {
    local file
    file="$(pid_file "$1")"
    if [[ -f "$file" ]]; then
        cat "$file"
    fi
}

expected_cmdline() {
    case "$1" in
        api) echo "uvicorn" ;;
        collector) echo "orapulse-collector" ;;
        frontend) echo "serve-frontend.mjs" ;;
    esac
}

# PID files can survive a reboot and be reused by an unrelated process. Only treat a
# PID as running when its command line still looks like the expected component.
is_running() {
    local name="$1" pid pattern
    pid="$(read_pid "$name")"
    [[ -n "$pid" ]] || return 1
    kill -0 "$pid" 2>/dev/null || return 1
    pattern="$(expected_cmdline "$name")"
    [[ -r "/proc/$pid/cmdline" ]] || return 1
    tr '\0' ' ' <"/proc/$pid/cmdline" | grep -q -- "$pattern"
}

start_one() {
    local name="$1" runner pid
    if is_running "$name"; then
        echo "$name: already running (pid $(read_pid "$name"))"
        return 0
    fi

    runner="$ROOT/scripts/server/${RUNNER[$name]}"
    if [[ ! -x "$runner" ]]; then
        echo "$name: runner missing or not executable: $runner" >&2
        return 1
    fi

    : >>"$LOG_DIR/$name.log"
    nohup "$runner" >>"$LOG_DIR/$name.log" 2>&1 &
    pid=$!
    echo "$pid" >"$(pid_file "$name")"

    sleep 1
    if kill -0 "$pid" 2>/dev/null; then
        echo "$name: started (pid $pid, log $LOG_DIR/$name.log)"
        return 0
    fi

    echo "$name: failed to start; last log lines:" >&2
    tail -n 20 "$LOG_DIR/$name.log" >&2 || true
    rm -f "$(pid_file "$name")"
    return 1
}

stop_one() {
    local name="$1" pid

    if ! is_running "$name"; then
        echo "$name: not running"
        rm -f "$(pid_file "$name")"
        return 0
    fi

    pid="$(read_pid "$name")"
    kill -TERM "$pid" 2>/dev/null || true
    for _ in $(seq 1 30); do
        if ! kill -0 "$pid" 2>/dev/null; then
            break
        fi
        sleep 1
    done

    if kill -0 "$pid" 2>/dev/null; then
        echo "$name: did not stop within 30s; sending SIGKILL" >&2
        kill -KILL "$pid" 2>/dev/null || true
    fi

    rm -f "$(pid_file "$name")"
    echo "$name: stopped"
}

status_one() {
    local name="$1" pid
    pid="$(read_pid "$name")"
    if is_running "$name"; then
        echo "$name: running (pid $pid, log $LOG_DIR/$name.log)"
    else
        echo "$name: stopped (log $LOG_DIR/$name.log)"
    fi
}

command="${1:-status}"
if [[ $# -gt 0 ]]; then
    shift
fi
case "$command" in
    start|stop|restart|status) ;;
    -h|--help|help) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
esac

targets=("$@")
if [[ ${#targets[@]} -eq 0 ]]; then
    targets=(all)
fi

declare -A selected=()
for target in "${targets[@]}"; do
    case "$target" in
        all)
            for component in "${ALL_COMPONENTS[@]}"; do
                selected[$component]=1
            done
            ;;
        api|collector|frontend)
            selected[$target]=1
            ;;
        *)
            echo "Unknown component: $target" >&2
            usage >&2
            exit 2
            ;;
    esac
done

run_sequence() {
    local action="$1"
    shift
    local failures=0 component
    for component in "$@"; do
        [[ -n "${selected[$component]:-}" ]] || continue
        "${action}_one" "$component" || failures=$((failures + 1))
    done
    return "$failures"
}

failures=0
case "$command" in
    start)
        run_sequence start "${START_SEQUENCE[@]}" || failures=$((failures + $?))
        ;;
    stop)
        run_sequence stop "${STOP_SEQUENCE[@]}" || failures=$((failures + $?))
        ;;
    restart)
        run_sequence stop "${STOP_SEQUENCE[@]}" || failures=$((failures + $?))
        run_sequence start "${START_SEQUENCE[@]}" || failures=$((failures + $?))
        ;;
    status)
        for component in "${ALL_COMPONENTS[@]}"; do
            [[ -n "${selected[$component]:-}" ]] || continue
            status_one "$component"
        done
        ;;
esac

exit "$failures"
