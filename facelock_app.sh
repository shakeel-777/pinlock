#!/usr/bin/env bash
# facelock_app.sh — face-lock any application with PIN fallback.
#
# Usage:
#   facelock_app.sh /usr/bin/firefox
#
# Tries face verification first. On failure, prompts for PIN.
# PIN is stored in ~/.config/facelock/pin (mode 600).

set -euo pipefail

FACELOCK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_PYTHON="${FACELOCK_DIR}/venv/bin/python3"
PIN_FILE="${HOME}/.config/facelock/pin"

# Fix HOME if empty (pam_exec issue)
if [ -z "${HOME:-}" ]; then
    export HOME="$(getent passwd "$(id -un)" | cut -d: -f6)"
fi

APP_CMD="$1"
shift || true

# ── Face verification ───────────────────────────────────────────────────────
notify-send "FaceLock" "🔒 Verifying..." -t 2000 2>/dev/null || true

if "$VENV_PYTHON" "${FACELOCK_DIR}/verify.py" --timeout 5 2>/dev/null; then
    notify-send "FaceLock" "✅ Unlocked" -t 1000 2>/dev/null || true
    exec "$APP_CMD" "$@"
fi

# ── Face failed — try PIN fallback ──────────────────────────────────────────
if [ -f "$PIN_FILE" ]; then
    stored_pin=$(cat "$PIN_FILE")

    # Try zenity for GUI PIN prompt, fall back to terminal read
    if command -v zenity &>/dev/null; then
        entered_pin=$(zenity --password --title="FaceLock" --text="Face not recognized. Enter PIN:" 2>/dev/null) || entered_pin=""
    else
        echo -n "Face not recognized. Enter PIN: " >&2
        read -r entered_pin
    fi

    if [ "$entered_pin" = "$stored_pin" ]; then
        notify-send "FaceLock" "✅ PIN accepted" -t 1000 2>/dev/null || true
        exec "$APP_CMD" "$@"
    fi
fi

# ── Both failed ─────────────────────────────────────────────────────────────
notify-send "FaceLock" "❌ Access denied" -t 3000 2>/dev/null || true
exit 1
