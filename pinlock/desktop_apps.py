"""XDG .desktop application discovery, wrapping, backup, and PIN-lock management."""
import json
import os
import shutil
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path

from . import config as _cfg

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LAUNCHER = PROJECT_ROOT / "bin" / "pinlock-launch"

RECOVERY_TERMINALS = frozenset({
    "com.mitchellh.ghostty",
    "org.gnome.Console",
    "org.gnome.Terminal",
    "gnome-terminal",
    "alacritty",
    "kitty",
    "foot",
    "wezterm",
})

_RESERVED_APP_IDS = frozenset({"pinlock"})


@dataclass(frozen=True)
class DesktopApp:
    """Metadata for an installed desktop application."""

    app_id: str
    name: str
    icon: str
    desktop_path: Path
    locked: bool
    is_recovery_terminal: bool = False


def validate_app_id(app_id: str) -> bool:
    """Return True if `app_id` is a safe single-component identifier (no path traversal)."""
    if not app_id or app_id in (".", ".."):
        return False
    return "/" not in app_id and "\\" not in app_id and "\x00" not in app_id


def default_user_apps_dir() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")) / "applications"


def default_system_apps_dirs() -> tuple[Path, ...]:
    home = Path.home()
    data_dirs = os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share")
    dirs: list[Path] = []
    for raw in data_dirs.split(":"):
        if raw.strip():
            app_dir = Path(raw.strip()) / "applications"
            if app_dir not in dirs:
                dirs.append(app_dir)
    for extra in (
        Path("/var/lib/flatpak/exports/share/applications"),
        home / ".local/share/flatpak/exports/share/applications",
    ):
        if extra not in dirs:
            dirs.append(extra)
    return tuple(dirs)


def _xdg_exec_arg(arg: str) -> str:
    """
    Encode one argument for a .desktop Exec= value:
      1. Escape '%' -> '%%' against XDG field-code expansion.
      2. Quote/escape for XDG Exec tokenization if special chars/whitespace exist.
      3. Escape '\\' -> '\\\\' for GKeyFile string unescaping.
    """
    pct_safe = arg.replace("%", "%%")
    if pct_safe and all(ch.isalnum() or ch in "._-/:@%" for ch in pct_safe):
        exec_token = pct_safe
    else:
        inner = (
            pct_safe.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("$", "\\$")
            .replace("`", "\\`")
        )
        exec_token = f'"{inner}"'
    return exec_token.replace("\\", "\\\\")


def _first_exec_token(exec_val: str) -> str:
    """Extract the first executable token from a GKeyFile Exec= string."""
    # Unescape GKeyFile sequences (\s -> space, \\ -> \, etc.)
    unescaped: list[str] = []
    i = 0
    while i < len(exec_val):
        ch = exec_val[i]
        if ch == "\\" and i + 1 < len(exec_val):
            nxt = exec_val[i + 1]
            mapping = {"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}
            unescaped.append(mapping.get(nxt, nxt))
            i += 2
        else:
            unescaped.append(ch)
            i += 1
    s = "".join(unescaped).lstrip()
    if not s:
        return ""
    if s[0] == '"':
        token: list[str] = []
        j = 1
        while j < len(s):
            c = s[j]
            if c == "\\" and j + 1 < len(s):
                token.append(s[j + 1])
                j += 2
            elif c == '"':
                break
            else:
                token.append(c)
                j += 1
        return "".join(token)
    return s.split(None, 1)[0]


def _is_exec_wrapped(exec_val: str) -> bool:
    first = _first_exec_token(exec_val)
    return Path(first).name == "pinlock-launch"


def _parse_desktop_entry(path: Path) -> dict[str, str] | None:
    """Extract key/value pairs from the [Desktop Entry] section only."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None

    in_main = False
    entry: dict[str, str] = {}
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            if line == "[Desktop Entry]":
                in_main = True
                continue
            if in_main:
                break
            continue
        if in_main and "=" in line:
            k, v = line.split("=", 1)
            k = k.strip()
            if "[" not in k:
                entry.setdefault(k, v.strip())
    return entry if entry else None


def _is_displayable_app(entry: dict[str, str] | None) -> bool:
    if not entry:
        return False
    if entry.get("Type", "Application") != "Application":
        return False
    if entry.get("NoDisplay", "").lower() == "true":
        return False
    if entry.get("Hidden", "").lower() == "true":
        return False
    exec_val = entry.get("Exec", "").strip()
    if not exec_val or exec_val == "true":
        return False
    try_exec = entry.get("TryExec", "").strip()
    if try_exec:
        p = Path(try_exec)
        if p.is_absolute():
            if not (p.is_file() and os.access(p, os.X_OK)):
                return False
        elif shutil.which(try_exec) is None:
            return False

    current_desktop = os.environ.get("XDG_CURRENT_DESKTOP", "")
    if current_desktop:
        active = {d.strip().casefold() for d in current_desktop.split(":") if d.strip()}
        only_show = entry.get("OnlyShowIn", "").strip()
        if only_show:
            allowed = {d.strip().casefold() for d in only_show.split(";") if d.strip()}
            if active.isdisjoint(allowed):
                return False
        not_show = entry.get("NotShowIn", "").strip()
        if not_show:
            blocked = {d.strip().casefold() for d in not_show.split(";") if d.strip()}
            if not active.isdisjoint(blocked):
                return False
    return True


def _load_locked_manifest(manifest_path: Path | None = None) -> dict[str, dict]:
    target = manifest_path or _cfg.LOCKED_APPS_FILE
    if not target.exists():
        return {}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_locked_manifest(data: dict[str, dict], manifest_path: Path | None = None) -> None:
    target = manifest_path or _cfg.LOCKED_APPS_FILE
    _cfg.atomic_write_json(target, data)


def _is_pinlock_wrapped(path: Path) -> bool:
    entry = _parse_desktop_entry(path)
    return bool(entry and _is_exec_wrapped(entry.get("Exec", "")))


def discover_apps(
    *,
    user_dir: Path | None = None,
    system_dirs: tuple[Path, ...] | None = None,
    manifest_path: Path | None = None,
    backup_dir: Path | None = None,
) -> list[DesktopApp]:
    """Return sorted list of displayable desktop applications and their lock state."""
    u_dir = user_dir or default_user_apps_dir()
    s_dirs = system_dirs if system_dirs is not None else default_system_apps_dirs()
    b_dir = backup_dir or _cfg.BACKUP_DIR
    manifest = _load_locked_manifest(manifest_path)

    candidates: dict[str, Path] = {}
    for directory in (u_dir, *s_dirs):
        if not directory.is_dir():
            continue
        for file_path in sorted(directory.glob("*.desktop")):
            app_id = file_path.stem
            if app_id in _RESERVED_APP_IDS or not validate_app_id(app_id):
                continue
            candidates.setdefault(app_id, file_path)

    apps: list[DesktopApp] = []
    for app_id, active_path in candidates.items():
        is_locked = app_id in manifest or _is_pinlock_wrapped(active_path)
        meta_path = active_path
        if is_locked:
            backup_file = b_dir / f"{app_id}.desktop"
            if backup_file.exists():
                meta_path = backup_file
            else:
                for sys_dir in s_dirs:
                    sys_candidate = sys_dir / f"{app_id}.desktop"
                    if sys_candidate.exists():
                        meta_path = sys_candidate
                        break

        entry = _parse_desktop_entry(meta_path)
        if not _is_displayable_app(entry):
            continue
        assert entry is not None

        apps.append(
            DesktopApp(
                app_id=app_id,
                name=entry.get("Name", app_id),
                icon=entry.get("Icon", "application-x-executable"),
                desktop_path=meta_path,
                locked=is_locked,
                is_recovery_terminal=app_id in RECOVERY_TERMINALS,
            )
        )

    apps.sort(key=lambda a: (not a.locked, a.name.casefold(), a.app_id.casefold()))
    return apps


def resolve_app_info(
    app_id: str,
    *,
    user_dir: Path | None = None,
    system_dirs: tuple[Path, ...] | None = None,
    backup_dir: Path | None = None,
) -> tuple[str, str]:
    """Return (display_name, icon_name_or_path) for a validated `app_id`."""
    if not validate_app_id(app_id):
        return "Application", "application-x-executable"

    u_dir = user_dir or default_user_apps_dir()
    s_dirs = system_dirs if system_dirs is not None else default_system_apps_dirs()
    b_dir = backup_dir or _cfg.BACKUP_DIR

    for candidate in (
        b_dir / f"{app_id}.desktop",
        *(d / f"{app_id}.desktop" for d in s_dirs),
        u_dir / f"{app_id}.desktop",
    ):
        if candidate.exists():
            entry = _parse_desktop_entry(candidate)
            if entry:
                return entry.get("Name", app_id), entry.get("Icon", "application-x-executable")
    return app_id, "application-x-executable"


def _rewrite_desktop_content(raw_text: str, app_id: str, launcher_path: Path) -> str:
    """
    Wrap all Exec= lines in [Desktop Entry] and [Desktop Action ...] sections
    and force DBusActivatable=false so desktop shells cannot bypass PIN prompt.
    """
    launcher_str = _xdg_exec_arg(str(launcher_path))
    app_arg = _xdg_exec_arg(app_id)

    lines = raw_text.splitlines()
    out: list[str] = []
    section = ""
    saw_dbus_activatable = False

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if section == "[Desktop Entry]" and not saw_dbus_activatable:
                out.append("DBusActivatable=false")
            section = stripped
            out.append(line)
            continue

        if "=" in stripped and not stripped.startswith("#"):
            key_part, _, val_part = stripped.partition("=")
            key = key_part.strip()
            val = val_part.strip()
            if section == "[Desktop Entry]" and key == "DBusActivatable":
                out.append("DBusActivatable=false")
                saw_dbus_activatable = True
                continue
            if (section == "[Desktop Entry]" or section.startswith("[Desktop Action ")) and key == "Exec":
                if _is_exec_wrapped(val):
                    out.append(line)
                else:
                    out.append(f"Exec={launcher_str} {app_arg} -- {val}")
                continue

        out.append(line)

    if section == "[Desktop Entry]" and not saw_dbus_activatable:
        out.append("DBusActivatable=false")

    return "\n".join(out) + "\n"


def _refresh_desktop_db(user_dir: Path, *, async_run: bool = True) -> None:
    tool = shutil.which("update-desktop-database")
    if not tool:
        return

    def _run() -> None:
        subprocess.run(
            [tool, str(user_dir)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )

    if async_run:
        threading.Thread(target=_run, daemon=True).start()
    else:
        _run()


def lock_app(
    app_id: str,
    *,
    launcher_path: Path | None = None,
    user_dir: Path | None = None,
    system_dirs: tuple[Path, ...] | None = None,
    manifest_path: Path | None = None,
    backup_dir: Path | None = None,
) -> tuple[bool, str]:
    """Create a PinLock-wrapped .desktop override for `app_id`."""
    if not validate_app_id(app_id):
        return False, "Invalid application ID."
    if app_id in _RESERVED_APP_IDS:
        return False, "Cannot lock PinLock itself."

    u_dir = user_dir or default_user_apps_dir()
    s_dirs = system_dirs if system_dirs is not None else default_system_apps_dirs()
    b_dir = backup_dir or _cfg.BACKUP_DIR
    m_path = manifest_path or _cfg.LOCKED_APPS_FILE
    launcher = launcher_path or DEFAULT_LAUNCHER

    if not launcher.exists():
        return False, f"Launcher missing: {launcher}"

    u_dir.mkdir(parents=True, exist_ok=True)
    _cfg.ensure_dir_private(b_dir)

    target_file = u_dir / f"{app_id}.desktop"
    manifest = _load_locked_manifest(m_path)

    had_user_override = False
    symlink_target: str | None = None
    source_file: Path | None = None
    backup_file = b_dir / f"{app_id}.desktop"

    if target_file.is_symlink() and not _is_pinlock_wrapped(target_file):
        had_user_override = True
        symlink_target = os.readlink(target_file)
        if target_file.exists():
            _cfg.atomic_write_text(backup_file, target_file.read_text(encoding="utf-8", errors="replace"), mode=0o600)
            source_file = backup_file
        else:
            return False, f"Target desktop entry for {app_id} is a broken symlink."
    elif target_file.exists() and not _is_pinlock_wrapped(target_file):
        had_user_override = True
        _cfg.atomic_write_text(backup_file, target_file.read_text(encoding="utf-8", errors="replace"), mode=0o600)
        source_file = backup_file
    elif backup_file.exists():
        entry_meta = manifest.get(app_id, {})
        had_user_override = bool(entry_meta.get("had_user_override", False))
        symlink_target = entry_meta.get("symlink_target")
        source_file = backup_file
    else:
        for sys_dir in s_dirs:
            candidate = sys_dir / f"{app_id}.desktop"
            if candidate.exists():
                source_file = candidate
                break

    if source_file is None:
        return False, f"Desktop entry not found for {app_id}."

    entry = _parse_desktop_entry(source_file)
    app_name = entry.get("Name", app_id) if entry else app_id

    raw_text = source_file.read_text(encoding="utf-8", errors="replace")
    wrapped_text = _rewrite_desktop_content(raw_text, app_id, launcher)

    if target_file.is_symlink():
        target_file.unlink()
    _cfg.atomic_write_text(target_file, wrapped_text, mode=0o644, dir_mode=0o755)

    manifest[app_id] = {
        "name": app_name,
        "had_user_override": had_user_override,
        "symlink_target": symlink_target,
        "source_path": str(source_file),
    }
    _save_locked_manifest(manifest, m_path)
    _refresh_desktop_db(u_dir, async_run=True)
    return True, f"Locked {app_name}"


def unlock_app(
    app_id: str,
    *,
    user_dir: Path | None = None,
    manifest_path: Path | None = None,
    backup_dir: Path | None = None,
    refresh_db: bool = True,
) -> tuple[bool, str]:
    """Restore original .desktop behavior for `app_id`."""
    if not validate_app_id(app_id):
        return False, "Invalid application ID."

    u_dir = user_dir or default_user_apps_dir()
    b_dir = backup_dir or _cfg.BACKUP_DIR
    m_path = manifest_path or _cfg.LOCKED_APPS_FILE

    manifest = _load_locked_manifest(m_path)
    info = manifest.pop(app_id, {})
    target_file = u_dir / f"{app_id}.desktop"
    backup_file = b_dir / f"{app_id}.desktop"

    symlink_target = info.get("symlink_target")
    if info.get("had_user_override") and symlink_target:
        tmp_link = target_file.with_name(f".{target_file.name}.{os.getpid()}.tmp")
        tmp_link.unlink(missing_ok=True)
        os.symlink(symlink_target, tmp_link)
        os.replace(tmp_link, target_file)
        backup_file.unlink(missing_ok=True)
    elif info.get("had_user_override") and backup_file.exists():
        _cfg.atomic_write_text(
            target_file,
            backup_file.read_text(encoding="utf-8", errors="replace"),
            mode=0o644,
            dir_mode=0o755,
        )
        backup_file.unlink(missing_ok=True)
    else:
        if target_file.exists() and _is_pinlock_wrapped(target_file):
            target_file.unlink(missing_ok=True)
        backup_file.unlink(missing_ok=True)

    _save_locked_manifest(manifest, m_path)
    if refresh_db:
        _refresh_desktop_db(u_dir, async_run=True)
    name = info.get("name", app_id)
    return True, f"Unlocked {name}"


def unlock_all(
    *,
    user_dir: Path | None = None,
    manifest_path: Path | None = None,
    backup_dir: Path | None = None,
) -> int:
    """Unlock all apps recorded in manifest (or any wrapped .desktop files in user_dir)."""
    u_dir = user_dir or default_user_apps_dir()
    m_path = manifest_path or _cfg.LOCKED_APPS_FILE
    manifest = _load_locked_manifest(m_path)

    ids_to_unlock = {aid for aid in manifest.keys() if validate_app_id(aid)}
    if u_dir.is_dir():
        for p in u_dir.glob("*.desktop"):
            if validate_app_id(p.stem) and _is_pinlock_wrapped(p):
                ids_to_unlock.add(p.stem)

    count = 0
    for app_id in sorted(ids_to_unlock):
        ok, _ = unlock_app(
            app_id,
            user_dir=u_dir,
            manifest_path=m_path,
            backup_dir=backup_dir,
            refresh_db=False,
        )
        if ok:
            count += 1
    if count > 0:
        _refresh_desktop_db(u_dir, async_run=False)
    return count
