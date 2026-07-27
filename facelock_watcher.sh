#!/usr/bin/env bash
# facelock_watcher.sh — watches for GNOME screen lock and triggers face unlock.
#
# Monitors org.gnome.ScreenSaver.ActiveChanged via dbus-monitor.
# When the screen locks, runs verify.py once.
# On success, unlocks the session via loginctl.
# Runs as a user systemd service. See facelock_watcher.service.

set -euo pipefail

FACELOCK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_PYTHON="${FACELOCK_DIR}/venv/bin/python3"
LOCK_FILE="${XDG_RUNTIME_DIR:-/tmp}/facelock_watcher.lock"
echo "[facelock_watcher] started, monitoring lock events..."

dbus-monitor --session \
    "type='signal',interface='org.gnome.ScreenSaver',member='ActiveChanged'" \
    2>/dev/null | while read -r line; do

    case "$line" in
        *"boolean true"*)
            # Prevent concurrent verify.py processes only.
            if [ -f "$LOCK_FILE" ]; then
                continue
            fi
            touch "$LOCK_FILE"

            echo "[facelock_watcher] screen locked, attempting face unlock..."
            sleep 0.5

            if "$VENV_PYTHON" "${FACELOCK_DIR}/verify_fast.py" 2>/dev/null; then
                echo "[facelock_watcher] face matched, unlocking..."
                loginctl unlock-session
            else
                echo "[facelock_watcher] face not matched, falling through to password"
            fi

            # Clean up so next lock event triggers again.
            pkill -f "facelock_check" 2>/dev/null || true
            rm -f "$LOCK_FILE"
            ;;
    esac
done
