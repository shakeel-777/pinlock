#!/usr/bin/env bash
# facelock_unlock_all.sh — Restore original .desktop files and remove wrappers.

set -euo pipefail

# Restore .desktop files from backups
for bak in /usr/share/applications/*.desktop.facelock.bak; do
    [ -f "$bak" ] || continue
    original="${bak%.facelock.bak}"
    mv "$bak" "$original"
    echo "Restored: $(basename "$original")"
done

# Remove wrappers
rm -f /usr/local/bin/*
echo "Wrappers removed."
echo "Apps back to normal. Re-run facelock_lock_all.sh to re-lock."
