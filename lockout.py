"""
lockout.py — Persistent rate-limiting / lockout for facelock.

State is stored as JSON at ~/.config/facelock/lockout.json (mode 600).
The file is written atomically (write-then-rename) so a crash mid-write
never leaves a corrupt state — on the next run a missing or unreadable
lockout file is treated as "no failures, not locked".

Thread-safety: this module is not thread-safe internally because verify.py
is a single-threaded process. PAM invocations are per-session and the
file-level atomic write gives the only safety we need across processes.
"""
import json
import os
import tempfile
import time

import config as _cfg

_LOCKOUT_PATH = _cfg.LOCKOUT_PATH


def _read() -> dict:
    try:
        with open(_LOCKOUT_PATH) as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {}
        return data
    except (OSError, json.JSONDecodeError, ValueError):
        return {}


def _write(data: dict) -> None:
    os.makedirs(os.path.dirname(_LOCKOUT_PATH), mode=0o700, exist_ok=True)
    dir_ = os.path.dirname(_LOCKOUT_PATH)
    fd, tmp = tempfile.mkstemp(dir=dir_, suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, _LOCKOUT_PATH)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def is_locked_out(cfg: dict) -> tuple[bool, float]:
    """
    Returns (locked_out: bool, seconds_remaining: float).
    seconds_remaining is 0.0 when not locked out.
    """
    data = _read()
    lock_until = data.get("lock_until", 0.0)
    now = time.time()
    if lock_until > now:
        return True, lock_until - now
    return False, 0.0


def record_failure(cfg: dict) -> int:
    """
    Increment the failure counter. If it reaches max_failures, set a
    lockout. Returns the new failure count.
    """
    data = _read()
    now = time.time()

    # If any previous lockout has expired, reset the counter.
    if data.get("lock_until", 0.0) <= now:
        data["failures"] = data.get("failures", 0)
    else:
        # Still locked — don't increment further (already locked out).
        return data.get("failures", cfg["max_failures"])

    data["failures"] = data.get("failures", 0) + 1
    data["last_failure"] = now

    if data["failures"] >= cfg["max_failures"]:
        data["lock_until"] = now + cfg["lockout_seconds"]
    else:
        data.setdefault("lock_until", 0.0)

    _write(data)
    return data["failures"]


def record_success() -> None:
    """Reset failure state on a successful auth."""
    _write({"failures": 0, "lock_until": 0.0, "last_success": time.time()})


def failure_count() -> int:
    """Return current failure count (0 if no state file)."""
    return _read().get("failures", 0)
