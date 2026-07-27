#!/usr/bin/env bash
# facelock_watcher.sh — watches for GNOME screen lock and triggers face unlock.

set -uo pipefail

FACELOCK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_PYTHON="${FACELOCK_DIR}/venv/bin/python3"
LOCK_FILE="${XDG_RUNTIME_DIR:-/tmp}/facelock_watcher.lock"

echo "[facelock_watcher] started, monitoring lock events..."

dbus-monitor --session \
    "type='signal',interface='org.gnome.ScreenSaver',member='ActiveChanged'" \
    2>/dev/null | while read -r line; do

    case "$line" in
        *"boolean true"*)
            [ -f "$LOCK_FILE" ] && continue
            touch "$LOCK_FILE"

            echo "[facelock_watcher] screen locked, attempting face unlock..."
            sleep 1

            # Only check face if screen is still locked
            locked=$(gdbus call --session --dest org.gnome.ScreenSaver \
                --object-path /org/gnome/ScreenSaver \
                --method org.freedesktop.DBus.Properties.Get \
                org.gnome.ScreenSaver Active 2>/dev/null | grep -c true || echo 0)

            if [ "$locked" -gt 0 ]; then
                if "$VENV_PYTHON" "${FACELOCK_DIR}/verify_fast.py" 2>/dev/null; then
                    echo "[facelock_watcher] face matched, unlocking..."
                    loginctl unlock-session 2>/dev/null || true
                else
                    echo "[facelock_watcher] face not matched"
                    # Wait a moment then retry once more
                    sleep 2
                    locked=$(gdbus call --session --dest org.gnome.ScreenSaver \
                        --object-path /org/gnome/ScreenSaver \
                        --method org.freedesktop.DBus.Properties.Get \
                        org.gnome.ScreenSaver Active 2>/dev/null | grep -c true || echo 0)
                    if [ "$locked" -gt 0 ]; then
                        "$VENV_PYTHON" "${FACELOCK_DIR}/verify_fast.py" 2>/dev/null && {
                            loginctl unlock-session 2>/dev/null || true
                        } || true
                    fi
                fi
            fi

            pkill -f "verify_fast.py" 2>/dev/null || true
            pkill -f "verify.py" 2>/dev/null || true
            rm -f "$LOCK_FILE"
            ;;
    esac
done
