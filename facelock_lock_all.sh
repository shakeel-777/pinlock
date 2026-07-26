#!/usr/bin/env bash
# facelock_lock_all.sh — Face-lock ALL applications.
# Creates wrappers in /usr/local/bin and updates .desktop Exec lines.
# Re-run after pacman -Syu to re-lock updated packages.

set -uo pipefail

FACELOCK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_WRAPPER="${FACELOCK_DIR}/facelock_app.sh"
WRAPPER_DIR="/usr/local/bin"

SKIP_APPS=(
    "gnome-terminal" "org.gnome.Terminal" "org.gnome.Console"
    "alacritty" "kitty" "foot" "xterm" "urxvt" "st" "xfce4-terminal"
    "org.gnome.Shell" "sudo" "su" "pkexec"
)

mkdir -p "$WRAPPER_DIR"
count=0

for desktop in /usr/share/applications/*.desktop; do
    app_name=$(basename "$desktop" .desktop)

    skip=false
    for s in "${SKIP_APPS[@]}"; do
        [[ "$app_name" == "$s" ]] && skip=true && break
    done
    $skip && continue

    exec_line=$(grep -m1 '^Exec=' "$desktop" 2>/dev/null | sed 's/^Exec=//' | awk '{print $1}' || true)
    [ -z "$exec_line" ] && continue

    # Find real binary
    real_bin=""
    for d in /usr/bin /bin /usr/sbin; do
        if [ -x "$d/$exec_line" ]; then real_bin="$d/$exec_line"; break; fi
    done
    [ -z "$real_bin" ] && continue

    wrapper_name=$(basename "$exec_line")
    wrapper_path="${WRAPPER_DIR}/${wrapper_name}"

    # Create wrapper if it doesn't exist
    if [ ! -f "$wrapper_path" ]; then
        cat > "$wrapper_path" << EOF
#!/bin/bash
exec ${APP_WRAPPER} ${real_bin}
EOF
        chmod +x "$wrapper_path"
    fi

    # Update .desktop to point to wrapper (only if not already set)
    if ! grep -q "^Exec=${wrapper_path}" "$desktop" 2>/dev/null; then
        cp "$desktop" "${desktop}.facelock.bak"
        sed -i "s|^Exec=${exec_line} |Exec=${wrapper_path} |" "$desktop" || true
        sed -i "s|^Exec=${exec_line}$|Exec=${wrapper_path}|" "$desktop" || true
    fi

    count=$((count + 1))
done

echo "✅ Locked $count apps. Face/PIN required from app grid, terminal, Alt+F2."
echo "   After pacman -Syu, re-run: sudo bash ${FACELOCK_DIR}/facelock_lock_all.sh"
