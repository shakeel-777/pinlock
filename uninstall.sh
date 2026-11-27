#!/usr/bin/env bash
# uninstall.sh — Cleanly unlock all apps and remove PinLock desktop integration.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_HOME="${XDG_DATA_HOME:-${HOME}/.local/share}"
CONFIG_HOME="${XDG_CONFIG_HOME:-${HOME}/.config}"
REMOVE_CONFIG=false
for arg in "$@"; do
    case "$arg" in
        --purge) REMOVE_CONFIG=true ;;
    esac
done

echo "Unlocking any PinLock-protected applications..."
PYTHONPATH="$ROOT_DIR" python3 - <<'PY'
from pinlock import desktop_apps
count = desktop_apps.unlock_all()
print(f"Restored {count} application launcher(s).")
PY

EXT_UUID="rhythm-lockscreen@shakeel"
command -v gnome-extensions >/dev/null && gnome-extensions disable "$EXT_UUID" 2>/dev/null || true
python3 - "$EXT_UUID" <<'PY' 2>/dev/null || true
import sys
from gi.repository import Gio
uuid = sys.argv[1]
settings = Gio.Settings.new("org.gnome.shell")
enabled = [x for x in settings.get_strv("enabled-extensions") if x != uuid]
settings.set_strv("enabled-extensions", enabled)
Gio.Settings.sync()
PY

rm -rf "${DATA_HOME}/gnome-shell/extensions/${EXT_UUID}"
rm -f "${DATA_HOME}/applications/pinlock.desktop" \
      "${DATA_HOME}/icons/hicolor/scalable/apps/pinlock.svg" \
      "${HOME}/.local/bin/pinlock" \
      "${HOME}/.local/bin/pinlock-rhythm-verify"

command -v update-desktop-database >/dev/null && update-desktop-database "${DATA_HOME}/applications" 2>/dev/null || true

if $REMOVE_CONFIG; then
    rm -rf "${CONFIG_HOME}/pinlock"
    echo "Removed ${CONFIG_HOME}/pinlock."
else
    echo "Kept ${CONFIG_HOME}/pinlock (pass --purge to remove PIN and settings)."
fi

echo "PinLock uninstalled."
