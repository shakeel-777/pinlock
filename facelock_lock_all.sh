#!/usr/bin/env bash
# facelock_lock_all.sh — Face-lock ALL applications.
# Modifies system .desktop files and creates wrappers in /usr/local/bin.
# Re-run after system package updates.
#
# Also handles Flatpak and Snap app directories.

FACELOCK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_WRAPPER="${FACELOCK_DIR}/facelock_app.sh"
WRAPPER_DIR="/usr/local/bin"

SKIP_APPS=(
    "gnome-terminal" "org.gnome.Terminal" "org.gnome.Console"
    "alacritty" "kitty" "foot" "xterm" "urxvt" "st" "xfce4-terminal"
    "org.gnome.Shell"    # don't lock the shell itself
    "gnome-shell-extension-prefs"
)

mkdir -p "$WRAPPER_DIR"

count=0
skipped=0

lock_desktop() {
    local desktop="$1"
    local app_name
    app_name=$(basename "$desktop" .desktop)

    # Skip blacklisted
    for s in "${SKIP_APPS[@]}"; do
        [[ "$app_name" == "$s" ]] && return
    done

    # Get first word of Exec line (the binary name)
    local exec_line
    exec_line=$(grep -m1 '^Exec=' "$desktop" 2>/dev/null | sed 's/^Exec=//' | awk '{print $1}')
    [ -z "$exec_line" ] && return

    # Find the real binary (sudo has restricted PATH, search explicitly)
    local real_bin=""
    for d in /usr/bin /usr/local/bin /bin /usr/sbin /opt/*/bin; do
        if [ -x "$d/$exec_line" ]; then
            real_bin="$d/$exec_line"
            break
        fi
    done
    [ -z "$real_bin" ] && return

    local wrapper_name
    wrapper_name=$(basename "$exec_line")

    # Skip if it's already our wrapper
    [[ "$real_bin" == "$WRAPPER_DIR/$wrapper_name" ]] && return
    # Skip if it's in our wrapper dir already
    [[ "$real_bin" == $WRAPPER_DIR/* ]] && return

    # Create wrapper
    cat > "${WRAPPER_DIR}/${wrapper_name}" << EOF
#!/bin/bash
exec ${APP_WRAPPER} ${real_bin}
EOF
    chmod +x "${WRAPPER_DIR}/${wrapper_name}"

    # Modify Exec line — replace binary, keep arguments
    # Escapes for safe sed: escape / in wrapper path
    local escaped_wrapper
    escaped_wrapper=$(printf '%s' "${WRAPPER_DIR}/${wrapper_name}" | sed 's/[\/&]/\\&/g')
    sed -i "s|^Exec=${exec_line}\b|Exec=${escaped_wrapper}|" "$desktop" 2>/dev/null || true
    sed -i "s|^Exec=${exec_line}$|Exec=${escaped_wrapper}|" "$desktop" 2>/dev/null || true

    echo "  🔒 $app_name ($exec_line)"
    count=$((count + 1))
}

# ── System apps ─────────────────────────────────────────────────────────────
echo "=== System apps ==="
for desktop in /usr/share/applications/*.desktop; do
    lock_desktop "$desktop" || skipped=$((skipped + 1))
done

# ── Flatpak apps ────────────────────────────────────────────────────────────
for flatpak_dir in /var/lib/flatpak/exports/share/applications ~/.local/share/flatpak/exports/share/applications; do
    if [ -d "$flatpak_dir" ]; then
        echo "=== Flatpak: $flatpak_dir ==="
        for desktop in "$flatpak_dir"/*.desktop; do
            [ -f "$desktop" ] || continue
            lock_desktop "$desktop" || skipped=$((skipped + 1))
        done
    fi
done

echo ""
echo "✅ Locked $count apps. ($skipped skipped)"
echo "   Re-run after system updates: sudo bash ${FACELOCK_DIR}/facelock_lock_all.sh"
