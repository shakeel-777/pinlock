#!/usr/bin/env bash
# facelock_app.sh — face-unlock any app with PIN fallback.

FACELOCK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_PYTHON="${FACELOCK_DIR}/venv/bin/python3"
PIN_FILE="${HOME}/.config/facelock/pin"

[ -z "${HOME:-}" ] && export HOME="$(getent passwd "$(id -un)" | cut -d: -f6)"

APP_CMD="$1"
shift || true

# ── Face check ────────────────────────────────────────────────────────────────
if "$VENV_PYTHON" "${FACELOCK_DIR}/verify_fast.py" 2>/dev/null; then
    notify-send "FaceLock" "✅" -t 800 2>/dev/null || true
    exec "$APP_CMD" "$@"
fi

# ── PIN fallback ──────────────────────────────────────────────────────────────
if [ -f "$PIN_FILE" ]; then
    stored_pin=$(cat "$PIN_FILE")
    entered_pin=$(zenity --password --title="FaceLock" \
        --text="Enter PIN:" 2>/dev/null) || true

    if [ -n "$entered_pin" ] && [ "$entered_pin" = "$stored_pin" ]; then
        notify-send "FaceLock" "✅" -t 800 2>/dev/null || true
        exec "$APP_CMD" "$@"
    fi
fi

notify-send "FaceLock" "❌" -t 1500 2>/dev/null || true
exit 1
