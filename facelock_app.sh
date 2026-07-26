#!/usr/bin/env bash
# facelock_app.sh — face-lock any application.
#
# Usage:
#   facelock_app.sh firefox
#   facelock_app.sh gnome-calculator
#   facelock_app.sh --list    # show configured locked apps
#
# Runs verify.py before launching the app. On match, app opens.
# On failure, app is blocked.

set -euo pipefail

FACELOCK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_PYTHON="${FACELOCK_DIR}/venv/bin/python3"

# Fix HOME if empty (pam_exec issue)
if [ -z "${HOME:-}" ]; then
    export HOME="$(getent passwd "$(id -un)" | cut -d: -f6)"
fi

APP="$1"

echo "🔒 FaceLock: verifying..."

if "$VENV_PYTHON" "${FACELOCK_DIR}/verify.py" --timeout 5 2>/dev/null; then
    echo "✅ Unlocked — launching $APP"
    exec "$APP"
else
    echo "❌ Face not recognized — app blocked."
    exit 1
fi
