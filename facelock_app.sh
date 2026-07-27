#!/usr/bin/env bash
# facelock_app.sh — face-lock with simultaneous face + PIN unlock.
#
# Usage:
#   facelock_app.sh /usr/bin/firefox
#
# Face verification and PIN entry run at the same time.
# Whichever succeeds first wins. Works great in dim light — just type PIN.

FACELOCK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_PYTHON="${FACELOCK_DIR}/venv/bin/python3"
PIN_FILE="${HOME}/.config/facelock/pin"

# Fix HOME if empty (pam_exec issue)
if [ -z "${HOME:-}" ]; then
    export HOME="$(getent passwd "$(id -un)" | cut -d: -f6)"
fi

APP_CMD="$1"
shift || true

TMPDIR="${XDG_RUNTIME_DIR:-/tmp}"
FACE_RESULT="${TMPDIR}/facelock_face_result.$$"
PIN_RESULT="${TMPDIR}/facelock_pin_result.$$"
trap 'rm -f "$FACE_RESULT" "$PIN_RESULT" 2>/dev/null; kill %1 %2 2>/dev/null' EXIT

notify-send "FaceLock" "🔒 Face or PIN..." -t 2000 2>/dev/null || true

# ── Face check in background ──────────────────────────────────────────────────
(
    if "$VENV_PYTHON" "${FACELOCK_DIR}/verify.py" --timeout 6 2>/dev/null; then
        echo "ok" > "$FACE_RESULT"
    fi
) &
FACE_PID=$!

# ── PIN prompt in foreground ──────────────────────────────────────────────────
if [ -f "$PIN_FILE" ]; then
    stored_pin=$(cat "$PIN_FILE")

    if command -v zenity &>/dev/null; then
        entered_pin=$(zenity --password --title="FaceLock" \
            --text="Face or PIN — whichever is faster" 2>/dev/null) || entered_pin=""
    else
        read -r -t 6 -p "Face or PIN (6s): " entered_pin || entered_pin=""
    fi

    if [ "$entered_pin" = "$stored_pin" ]; then
        echo "ok" > "$PIN_RESULT"
    fi
fi

# ── Wait for whichever finishes first ────────────────────────────────────────
unlocked=false
for _ in $(seq 1 60); do
    if [ -f "$FACE_RESULT" ]; then
        unlocked=true
        notify-send "FaceLock" "✅ Face match" -t 1000 2>/dev/null || true
        break
    fi
    if [ -f "$PIN_RESULT" ]; then
        unlocked=true
        notify-send "FaceLock" "✅ PIN accepted" -t 1000 2>/dev/null || true
        break
    fi
    sleep 0.1
done

# Clean up background face check
kill "$FACE_PID" 2>/dev/null || true
wait "$FACE_PID" 2>/dev/null || true

if $unlocked; then
    exec "$APP_CMD" "$@"
else
    notify-send "FaceLock" "❌ Denied" -t 3000 2>/dev/null || true
    exit 1
fi
