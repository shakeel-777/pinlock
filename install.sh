#!/usr/bin/env bash
# install.sh — Install PinLock desktop app and CLI launcher for the current user.
set -euo pipefail

if [ "$(id -u)" -eq 0 ]; then
    echo "ERROR: run install.sh as your normal user, not root." >&2
    exit 1
fi

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_HOME="${XDG_DATA_HOME:-${HOME}/.local/share}"
LOCAL_BIN="${HOME}/.local/bin"
APPS_DIR="${DATA_HOME}/applications"
ICON_DIR="${DATA_HOME}/icons/hicolor/scalable/apps"

python3 -c "import gi; gi.require_version('Gtk', '4.0'); gi.require_version('Adw', '1')" 2>/dev/null || {
    echo "ERROR: Python GTK4 / Libadwaita bindings missing (install python-gobject gtk4 libadwaita)." >&2
    exit 1
}

chmod +x "${ROOT_DIR}/bin/pinlock" "${ROOT_DIR}/bin/pinlock-launch" "${ROOT_DIR}/bin/pinlock-rhythm-verify" "${ROOT_DIR}/install.sh" "${ROOT_DIR}/uninstall.sh"

mkdir -p "$LOCAL_BIN" "$APPS_DIR" "$ICON_DIR"
ln -sf "${ROOT_DIR}/bin/pinlock" "${LOCAL_BIN}/pinlock"
ln -sf "${ROOT_DIR}/bin/pinlock-rhythm-verify" "${LOCAL_BIN}/pinlock-rhythm-verify"
cp "${ROOT_DIR}/assets/pinlock.svg" "${ICON_DIR}/pinlock.svg"

EXT_UUID="rhythm-lockscreen@shakeel"
EXT_SRC="${ROOT_DIR}/gnome-extension/${EXT_UUID}"
EXT_DST="${DATA_HOME}/gnome-shell/extensions/${EXT_UUID}"
if [ -d "$EXT_SRC" ]; then
    mkdir -p "$EXT_DST"
    cp -f "${EXT_SRC}/metadata.json" "${EXT_SRC}/extension.js" "${EXT_SRC}/stylesheet.css" "${EXT_DST}/"
    python3 - "$EXT_UUID" <<'PY' || true
import sys
from gi.repository import Gio
uuid = sys.argv[1]
settings = Gio.Settings.new("org.gnome.shell")
enabled = list(settings.get_strv("enabled-extensions"))
disabled = list(settings.get_strv("disabled-extensions"))
if uuid in disabled:
    disabled = [x for x in disabled if x != uuid]
    settings.set_strv("disabled-extensions", disabled)
if uuid not in enabled:
    enabled.append(uuid)
    settings.set_strv("enabled-extensions", enabled)
Gio.Settings.sync()
PY
    command -v gnome-extensions >/dev/null && gnome-extensions enable "$EXT_UUID" 2>/dev/null || true
fi

EXEC_QUOTED=$(PYTHONPATH="$ROOT_DIR" python3 -c "import sys; from pinlock.desktop_apps import _xdg_exec_arg; print(_xdg_exec_arg(sys.argv[1]))" "${ROOT_DIR}/bin/pinlock")

cat > "${APPS_DIR}/pinlock.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=PinLock
Comment=Lock any installed application behind RhythmTap or a Ghostty-glass PIN screen
Exec=${EXEC_QUOTED}
Icon=pinlock
Terminal=false
Categories=Utility;Security;
StartupWMClass=dev.pinlock.Manager
EOF
chmod 644 "${APPS_DIR}/pinlock.desktop"

PYTHONPATH="$ROOT_DIR" python3 - <<'PY'
from pinlock import auth
if auth.migrate_legacy_facelock():
    print("Migrated legacy facelock PIN to salted scrypt hash in ~/.config/pinlock/auth.json")
PY

command -v update-desktop-database >/dev/null && update-desktop-database "$APPS_DIR" 2>/dev/null || true
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -f -t "${DATA_HOME}/icons/hicolor" 2>/dev/null || true

echo "PinLock installed."
echo "  App launcher : ${APPS_DIR}/pinlock.desktop"
echo "  CLI command  : ${LOCAL_BIN}/pinlock"
