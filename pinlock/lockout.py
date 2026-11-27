"""Process-safe persistent rate-limiting and lockout state for PinLock."""
import fcntl
import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

from . import config as _cfg


@contextmanager
def state_lock(lockout_path: Path | None = None):
    """Advisory file lock serializing multi-process lockout and auth verification."""
    target = lockout_path or _cfg.LOCKOUT_FILE
    _cfg.ensure_dir_private(target.parent)
    lock_file = target.with_suffix(".lock")
    fd = os.open(lock_file, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        os.chmod(lock_file, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _read_unlocked(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError, ValueError):
        return {}


def _clamped_lock_until(data: dict, cfg: dict | None, now: float) -> float:
    lock_until = float(data.get("lock_until", 0.0) or 0.0)
    if lock_until <= now:
        return lock_until
    max_sec = int((cfg or {}).get("lockout_seconds", _cfg.DEFAULTS["lockout_seconds"]))
    return min(lock_until, now + max_sec)


def is_locked_out_unlocked(cfg: dict | None = None, path: Path | None = None) -> tuple[bool, float]:
    """Caller must hold `state_lock(path)`. Returns (locked_out, seconds_remaining)."""
    target = path or _cfg.LOCKOUT_FILE
    data = _read_unlocked(target)
    now = time.time()
    lock_until = _clamped_lock_until(data, cfg, now)
    if lock_until > now:
        return True, lock_until - now
    return False, 0.0


def record_failure_unlocked(cfg: dict, path: Path | None = None) -> tuple[int, bool, float]:
    """Caller must hold `state_lock(path)`. Returns (failures, locked_out, seconds_remaining)."""
    target = path or _cfg.LOCKOUT_FILE
    max_failures = int(cfg.get("max_failures", _cfg.DEFAULTS["max_failures"]))
    lockout_seconds = int(cfg.get("lockout_seconds", _cfg.DEFAULTS["lockout_seconds"]))

    data = _read_unlocked(target)
    now = time.time()
    lock_until = _clamped_lock_until(data, cfg, now)
    if lock_until > now:
        return int(data.get("failures", max_failures)), True, lock_until - now

    prev_failures = int(data.get("failures", 0) or 0)
    if lock_until > 0.0 and lock_until <= now:
        prev_failures = 0

    failures = prev_failures + 1
    new_lock_until = now + lockout_seconds if failures >= max_failures else 0.0
    _cfg.atomic_write_json(
        target,
        {"failures": failures, "last_failure": now, "lock_until": new_lock_until},
    )
    return failures, new_lock_until > now, max(0.0, new_lock_until - now)


def record_success_unlocked(path: Path | None = None) -> None:
    """Caller must hold `state_lock(path)`."""
    target = path or _cfg.LOCKOUT_FILE
    _cfg.atomic_write_json(
        target,
        {"failures": 0, "lock_until": 0.0, "last_success": time.time()},
    )


def is_locked_out(cfg: dict | None = None, path: Path | None = None) -> tuple[bool, float]:
    """Return (locked_out, seconds_remaining)."""
    target = path or _cfg.LOCKOUT_FILE
    with state_lock(target):
        return is_locked_out_unlocked(cfg, target)


def record_failure(cfg: dict, path: Path | None = None) -> tuple[int, bool, float]:
    """Record one failed PIN attempt atomically."""
    target = path or _cfg.LOCKOUT_FILE
    with state_lock(target):
        return record_failure_unlocked(cfg, target)


def record_success(path: Path | None = None) -> None:
    """Clear failures and lockout state after a valid PIN."""
    target = path or _cfg.LOCKOUT_FILE
    with state_lock(target):
        record_success_unlocked(target)


def failure_count(path: Path | None = None) -> int:
    """Return current failure count (0 if no valid state or lockout expired)."""
    target = path or _cfg.LOCKOUT_FILE
    with state_lock(target):
        data = _read_unlocked(target)
        lock_until = float(data.get("lock_until", 0.0) or 0.0)
        if lock_until > 0.0 and lock_until <= time.time():
            return 0
        return int(data.get("failures", 0) or 0)
