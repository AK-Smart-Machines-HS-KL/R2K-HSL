#!/bin/bash
# launch_board.sh — start/stop the motion board node ON the K1.
# Usage: ./launch_board.sh start|stop|status [--stand-secured]
# Requires the ROS env to be sourced BEFORE calling this script.
set -uo pipefail

ACTION="${1:-status}"
shift || true
PIDFILE="/tmp/motion_board.pid"
HERE="$(cd "$(dirname "$0")/.." && pwd)"
LOG="$HERE/board.log"

stop_board() {
    if [ -f "$PIDFILE" ]; then
        kill "$(cat "$PIDFILE")" 2>/dev/null
        rm -f "$PIDFILE"
        echo "stopped (pid was $(cat "$PIDFILE" 2>/dev/null))"
    else
        echo "no pidfile — nothing to stop"
    fi
}

case "$ACTION" in
    start)
        if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
            echo "already running: $(cat "$PIDFILE")"
            exit 0
        fi
        nohup python3 "$HERE/backend/board_node.py" "$@" \
            > "$LOG" 2>&1 < /dev/null &
        echo $! > "$PIDFILE"
        sleep 2
        if kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
            echo "running: $(cat "$PIDFILE") — log: $LOG"
        else
            echo "FAILED to start — last log lines:"
            tail -10 "$LOG"
            rm -f "$PIDFILE"
            exit 1
        fi
        ;;
    stop)
        stop_board
        ;;
    status)
        if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
            echo "running: $(cat "$PIDFILE")"
        else
            echo "not running"
        fi
        ;;
    *)
        echo "usage: $0 start|stop|status [--stand-secured]"
        exit 2
        ;;
esac
