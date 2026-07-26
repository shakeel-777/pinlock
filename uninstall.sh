#!/usr/bin/env bash
# uninstall.sh — Remove facelock cleanly.
#
# This script:
#   1. Checks (but does NOT automatically edit) /etc/pam.d/gdm-password.
#   2. Removes the virtualenv.
#   3. Removes ~/.config/facelock/ (biometric data, logs, config).
#
# The PAM line MUST be removed manually first — doing it automatically here
# would risk leaving your system in an inconsistent auth state if the script
# is interrupted or run in the wrong order.
#
# Usage:
#   bash uninstall.sh [--yes]   # --yes skips the confirmation prompt

set -euo pipefail

FACELOCK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIRM=false

for arg in "$@"; do
    case "$arg" in
        --yes) CONFIRM=true ;;
    esac
done

echo "=== facelock uninstaller ==="
echo ""

# ── Step 1: PAM check ────────────────────────────────────────────────────
PAM_FILE="/etc/pam.d/gdm-password"
PAM_PRESENT=false
if [ -f "$PAM_FILE" ] && grep -q "facelock" "$PAM_FILE" 2>/dev/null; then
    PAM_PRESENT=true
fi

if $PAM_PRESENT; then
    echo "⚠️  WARNING: facelock is still referenced in $PAM_FILE."
    echo ""
    echo "   You MUST remove the pam_exec.so / facelock line from that file"
    echo "   BEFORE proceeding. Open a second terminal as root first:"
    echo ""
    echo "       sudo nano $PAM_FILE"
    echo ""
    echo "   Remove the line containing 'facelock', save, then re-run this script."
    echo ""
    echo "   Aborting to protect your login configuration."
    exit 1
else
    echo "✓  PAM: no facelock reference found in $PAM_FILE — safe to continue."
fi

# ── Confirmation ─────────────────────────────────────────────────────────
echo ""
echo "This will remove:"
echo "  ${FACELOCK_DIR}/venv/"
echo "  ${HOME}/.config/facelock/   (embedding, logs, config, lockout state)"
echo ""

if ! $CONFIRM; then
    read -r -p "Continue? [y/N] " reply
    case "$reply" in
        [yY][eE][sS]|[yY]) ;;
        *)
            echo "Aborted."
            exit 0
            ;;
    esac
fi

# ── Remove files ─────────────────────────────────────────────────────────
VENV="${FACELOCK_DIR}/venv"
if [ -d "$VENV" ]; then
    echo "Removing virtualenv at $VENV..."
    rm -rf "$VENV"
else
    echo "(no virtualenv found at $VENV)"
fi

CONFIG_DIR="${HOME}/.config/facelock"
if [ -d "$CONFIG_DIR" ]; then
    echo "Removing config/data directory at $CONFIG_DIR..."
    rm -rf "$CONFIG_DIR"
else
    echo "(no config directory found at $CONFIG_DIR)"
fi

echo ""
echo "✓  facelock uninstalled."
echo ""
echo "The facelock source directory at $FACELOCK_DIR was left in place."
echo "Remove it manually if you no longer need it:"
echo "    rm -rf $FACELOCK_DIR"
