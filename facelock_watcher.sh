#!/usr/bin/env bash
# facelock_watcher.sh — GNOME lock screen face unlock.
# Listens for screen lock, runs face check, unlocks on match.

FACELOCK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_PYTHON="${FACELOCK_DIR}/venv/bin/python3"

echo "[facelock_watcher] ready"

dbus-monitor --session \
    "type='signal',interface='org.gnome.ScreenSaver',member='ActiveChanged'" \
    2>/dev/null | while read -r line; do

    case "$line" in
        *"boolean true"*)
            echo "[facelock_watcher] locked, checking face..."
            sleep 1
            if timeout 10 "$VENV_PYTHON" "${FACELOCK_DIR}/verify_fast.py" 2>/dev/null; then
                echo "[facelock_watcher] matched, unlocking"
                loginctl unlock-session 2>/dev/null || true
            fi
            # Kill any lingering verify processes
            pkill -f "verify_fast.py" 2>/dev/null || true
            ;;
    esac
done
