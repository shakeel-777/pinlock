#!/usr/bin/env bash
# facelock_app.sh — face-unlock any app with PIN keypad.
# Shows a lock screen immediately; face scan runs in background.
# Whichever succeeds first (face or PIN) unlocks the app.

FACELOCK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_PYTHON="${FACELOCK_DIR}/venv/bin/python3"

[ -z "${HOME:-}" ] && export HOME="$(getent passwd "$(id -un)" | cut -d: -f6)"

APP_CMD="$1"
shift || true
APP_NAME=$(basename "$APP_CMD")

# ── Lock screen (face + PIN simultaneously) ──────────────────────────────────
if "$VENV_PYTHON" "${FACELOCK_DIR}/facelock_app_gui.py" "$APP_NAME" 2>/dev/null; then
    notify-send "FaceLock" "✅" -t 800 2>/dev/null || true
    exec "$APP_CMD" "$@"
fi

notify-send "FaceLock" "❌" -t 1500 2>/dev/null || true
exit 1
