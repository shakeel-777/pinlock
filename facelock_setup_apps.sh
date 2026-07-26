#!/usr/bin/env bash
# facelock_setup_apps.sh — Face-lock ALL installed applications.
#
# Generates .desktop wrappers in ~/.local/share/applications/
# for every app in /usr/share/applications/. Each wrapper runs
# face verification before launching.
#
# Re-run to refresh after installing/removing apps.
# Use facelock_remove_apps.sh to remove all locks.

set -euo pipefail

FACELOCK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OVERRIDE_DIR="${HOME}/.local/share/applications"
WRAPPER="${FACELOCK_DIR}/facelock_app.sh"

# Apps to NEVER lock (avoid locking yourself out)
SKIP_APPS=(
    "gnome-terminal"
    "org.gnome.Terminal"
    "alacritty"
    "kitty"
    "org.gnome.Console"
)

mkdir -p "$OVERRIDE_DIR"

count=0
for desktop_file in /usr/share/applications/*.desktop; do
    app_name=$(basename "$desktop_file" .desktop)

    # Skip blacklisted apps
    skip=false
    for skip_app in "${SKIP_APPS[@]}"; do
        [[ "$app_name" == "$skip_app" ]] && skip=true && break
    done
    $skip && continue

    # Read the original Exec line
    exec_line=$(grep -m1 '^Exec=' "$desktop_file" | sed 's/^Exec=//' || true)
    [ -z "$exec_line" ] && continue

    # Skip if exec already points to facelock (prevent double-wrapping)
    [[ "$exec_line" == *"facelock_app.sh"* ]] && continue

    # Read original name
    app_title=$(grep -m1 '^Name=' "$desktop_file" | sed 's/^Name=//' || echo "$app_name")

    # Create wrapper .desktop — copies all metadata, replaces Exec
    # Only copy lines we need (not Exec/TryExec)
    grep -vE '^(Exec|TryExec|Actions)= ' "$desktop_file" > "${OVERRIDE_DIR}/${app_name}.desktop"
    echo "Exec=${WRAPPER} ${exec_line}" >> "${OVERRIDE_DIR}/${app_name}.desktop"

    count=$((count + 1))
done

echo "✅ Face-locked ${count} applications."
echo "   Terminal apps are excluded (so you can always recover)."
echo ""
echo "   To remove all app locks: rm ~/.local/share/applications/*.desktop"
echo "   To re-lock after installing new apps, re-run this script."
