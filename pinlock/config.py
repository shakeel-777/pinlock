"""Centralized configuration and XDG paths for PinLock."""
import json
import os
import pwd
from pathlib import Path


def _home_dir() -> Path:
    return Path(os.environ.get("HOME") or pwd.getpwuid(os.getuid()).pw_dir)


def _xdg_config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or (_home_dir() / ".config"))


CONFIG_DIR = _xdg_config_home() / "pinlock"
LEGACY_DIR = _xdg_config_home() / "facelock"

CONFIG_FILE = CONFIG_DIR / "config.json"
AUTH_FILE = CONFIG_DIR / "auth.json"
RHYTHM_FILE = CONFIG_DIR / "rhythm.json"
LOCKOUT_FILE = CONFIG_DIR / "lockout.json"
LOCKED_APPS_FILE = CONFIG_DIR / "locked_apps.json"
BACKUP_DIR = CONFIG_DIR / "backups"
LOG_FILE = CONFIG_DIR / "pinlock.log"

DEFAULTS: dict[str, int | bool | str] = {
    "auth_mode": "pin",
    "rhythm_stealth": True,
    "rhythm_auto_submit_ms": 950,
    "max_failures": 5,
    "lockout_seconds": 30,
    "pin_min_length": 4,
    "pin_max_length": 8,
    "auto_submit": True,
    "log_max_bytes": 1_048_576,
    "log_backup_count": 3,
}


def ensure_dir_private(path: Path) -> Path:
    """Ensure directory exists with 0700 permissions."""
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def ensure_config_dir() -> Path:
    """Create ~/.config/pinlock with owner-only permissions (0700)."""
    return ensure_dir_private(CONFIG_DIR)


def _coerce_value(key: str, value: object) -> int | bool | str | None:
    default_val = DEFAULTS[key]
    if isinstance(default_val, bool):
        return value if isinstance(value, bool) else None
    if isinstance(default_val, str):
        return value if isinstance(value, str) else None
    if isinstance(value, bool):
        return None
    try:
        return int(value)  # all remaining defaults are ints
    except (TypeError, ValueError):
        return None


def _clamp(cfg: dict[str, int | bool | str]) -> dict[str, int | bool | str]:
    """Clamp numeric settings and validate enums to safe operational ranges."""
    if cfg.get("auth_mode") not in ("pin", "rhythm"):
        cfg["auth_mode"] = "pin"
    cfg["rhythm_auto_submit_ms"] = max(450, min(2500, int(cfg["rhythm_auto_submit_ms"])))
    cfg["max_failures"] = max(1, min(20, int(cfg["max_failures"])))
    cfg["lockout_seconds"] = max(5, min(3600, int(cfg["lockout_seconds"])))
    cfg["pin_min_length"] = max(4, min(8, int(cfg["pin_min_length"])))
    cfg["pin_max_length"] = max(int(cfg["pin_min_length"]), min(12, int(cfg["pin_max_length"])))
    cfg["log_max_bytes"] = max(4096, min(50 * 1024 * 1024, int(cfg["log_max_bytes"])))
    cfg["log_backup_count"] = max(1, min(20, int(cfg["log_backup_count"])))
    return cfg


def load(config_file: Path | None = None) -> dict[str, int | bool | str]:
    """Return effective config: DEFAULTS merged with config.json overrides."""
    target = config_file or CONFIG_FILE
    cfg = dict(DEFAULTS)
    if target.exists():
        try:
            overrides = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, ValueError):
            return _clamp(cfg)
        if isinstance(overrides, dict):
            for key, value in overrides.items():
                if key not in DEFAULTS:
                    continue
                coerced = _coerce_value(key, value)
                if coerced is not None:
                    cfg[key] = coerced
    return _clamp(cfg)


def save(
    updates: dict[str, int | bool | str],
    *,
    config_file: Path | None = None,
) -> dict[str, int | bool | str]:
    """Persist validated config updates atomically and return effective config."""
    target = config_file or CONFIG_FILE
    ensure_dir_private(target.parent)
    cfg = load(target)
    for key, value in updates.items():
        if key in DEFAULTS:
            coerced = _coerce_value(key, value)
            if coerced is not None:
                cfg[key] = coerced
    cfg = _clamp(cfg)
    atomic_write_json(target, cfg)
    return cfg


def atomic_write_text(path: Path, text: str, mode: int = 0o600, dir_mode: int = 0o700) -> None:
    """Atomically write UTF-8 text to `path` with explicit permissions and fsync."""
    ensure_dir_private(path.parent) if dir_mode == 0o700 else path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def atomic_write_json(path: Path, data: object) -> None:
    """Atomically write JSON to path with mode 0600."""
    atomic_write_text(path, json.dumps(data, indent=2) + "\n", mode=0o600, dir_mode=0o700)
