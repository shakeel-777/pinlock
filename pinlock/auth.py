"""Cryptographic PIN authentication, migration, and rate-limited verification."""
import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from pathlib import Path

from . import config as _cfg
from . import lockout as _lockout
from . import logging_setup as _log

_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_DKLEN = 32


@dataclass(frozen=True)
class VerifyResult:
    """Outcome of a PIN verification check."""

    ok: bool
    reason: str
    locked_out: bool = False
    seconds_remaining: float = 0.0
    failures: int = 0
    remaining_attempts: int = 0


def validate_pin_format(pin: str, cfg: dict | None = None) -> tuple[bool, str]:
    """Validate that PIN contains only ASCII digits within configured bounds."""
    cfg = cfg or _cfg.load()
    min_len = int(cfg.get("pin_min_length", _cfg.DEFAULTS["pin_min_length"]))
    max_len = int(cfg.get("pin_max_length", _cfg.DEFAULTS["pin_max_length"]))
    if not pin or not pin.isascii() or not pin.isdigit():
        return False, "PIN must contain digits (0-9) only."
    if len(pin) < min_len or len(pin) > max_len:
        return False, f"PIN must be {min_len} to {max_len} digits long."
    return True, ""


def _hash_pin(pin: str, salt: bytes, n: int = _SCRYPT_N, r: int = _SCRYPT_R, p: int = _SCRYPT_P) -> str:
    digest = hashlib.scrypt(
        pin.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        dklen=_DKLEN,
    )
    return digest.hex()


def _read_auth(auth_file: Path | None = None) -> dict | None:
    target = auth_file or _cfg.AUTH_FILE
    if not target.exists():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(data, dict) and {"salt", "hash", "length"} <= data.keys():
            return data
    except (OSError, json.JSONDecodeError, ValueError):
        pass
    return None


def is_pin_configured(auth_file: Path | None = None) -> bool:
    """Return True if a valid salted PIN hash exists."""
    return _read_auth(auth_file) is not None


def expected_pin_length(auth_file: Path | None = None) -> int:
    """Return configured PIN length (defaults to 4 when unset)."""
    data = _read_auth(auth_file)
    if not data:
        return 4
    try:
        return max(4, min(12, int(data["length"])))
    except (TypeError, ValueError, KeyError):
        return 4


def _verify_hash(pin: str, data: dict) -> bool:
    try:
        salt = bytes.fromhex(str(data["salt"]))
        expected = str(data["hash"])
        n = int(data.get("n", _SCRYPT_N))
        r = int(data.get("r", _SCRYPT_R))
        p = int(data.get("p", _SCRYPT_P))
        if n < 2**10 or n > 2**18 or r < 1 or r > 64 or p < 1 or p > 16:
            return False
    except (ValueError, TypeError):
        return False
    actual = _hash_pin(pin, salt, n=n, r=r, p=p)
    return hmac.compare_digest(actual, expected)


def set_pin(
    new_pin: str,
    current_pin: str | None = None,
    *,
    cfg: dict | None = None,
    auth_file: Path | None = None,
    lockout_file: Path | None = None,
) -> tuple[bool, str]:
    """Set or change the PIN. Requires `current_pin` when a PIN is already configured."""
    cfg = cfg or _cfg.load()
    target = auth_file or _cfg.AUTH_FILE

    valid, msg = validate_pin_format(new_pin, cfg)
    if not valid:
        return False, msg

    existing = _read_auth(target)
    if existing is not None:
        if current_pin is None:
            return False, "Current PIN is required."
        check = verify_pin(
            current_pin,
            app_name="pinlock-change-pin",
            cfg=cfg,
            auth_file=target,
            lockout_file=lockout_file,
        )
        if not check.ok:
            return False, check.reason

    salt = secrets.token_bytes(16)
    payload = {
        "algo": "scrypt",
        "n": _SCRYPT_N,
        "r": _SCRYPT_R,
        "p": _SCRYPT_P,
        "length": len(new_pin),
        "salt": salt.hex(),
        "hash": _hash_pin(new_pin, salt),
    }
    _cfg.atomic_write_json(target, payload)
    _lockout.record_success(lockout_file)
    _log.get_logger(cfg).info("pin_updated", length=len(new_pin))
    return True, "PIN saved."


def verify_pin(
    candidate: str,
    *,
    app_name: str = "app",
    cfg: dict | None = None,
    auth_file: Path | None = None,
    lockout_file: Path | None = None,
) -> VerifyResult:
    """Verify candidate PIN atomically under lockout flock to prevent TOCTOU races."""
    cfg = cfg or _cfg.load()
    logger = _log.get_logger(cfg)
    lock_target = lockout_file or _cfg.LOCKOUT_FILE

    with _lockout.state_lock(lock_target):
        locked, remaining = _lockout.is_locked_out_unlocked(cfg, lock_target)
        if locked:
            logger.warning("pin_locked_out", app=app_name, seconds_remaining=round(remaining, 1))
            return VerifyResult(
                ok=False,
                reason=f"Locked out — wait {int(remaining) + 1}s",
                locked_out=True,
                seconds_remaining=remaining,
                failures=int(cfg["max_failures"]),
                remaining_attempts=0,
            )

        data = _read_auth(auth_file)
        if data is None:
            return VerifyResult(ok=False, reason="No PIN configured.")

        if _verify_hash(candidate, data):
            _lockout.record_success_unlocked(lock_target)
            logger.info("pin_unlocked", app=app_name)
            return VerifyResult(ok=True, reason="Unlocked")

        failures, locked_now, secs = _lockout.record_failure_unlocked(cfg, lock_target)
        max_failures = int(cfg["max_failures"])
        left = max(0, max_failures - failures)
        logger.warning("pin_failed", app=app_name, failures=failures, locked_out=locked_now)
        if locked_now:
            return VerifyResult(
                ok=False,
                reason=f"Too many attempts — wait {int(secs) + 1}s",
                locked_out=True,
                seconds_remaining=secs,
                failures=failures,
                remaining_attempts=0,
            )
        return VerifyResult(
            ok=False,
            reason=f"Wrong PIN ({left} attempts left)" if left > 0 else "Wrong PIN",
            locked_out=False,
            failures=failures,
            remaining_attempts=left,
        )


def migrate_legacy_facelock(
    legacy_dir: Path | None = None,
    auth_file: Path | None = None,
    lockout_file: Path | None = None,
) -> bool:
    """Migrate plaintext ~/.config/facelock/pin and compatible config into ~/.config/pinlock."""
    src_dir = legacy_dir or _cfg.LEGACY_DIR
    target_auth = auth_file or _cfg.AUTH_FILE
    if target_auth.exists() or not src_dir.exists():
        return False

    legacy_pin_file = src_dir / "pin"
    if not legacy_pin_file.exists():
        return False

    try:
        raw_pin = legacy_pin_file.read_text(encoding="utf-8").strip()
    except OSError:
        return False

    legacy_cfg = src_dir / "config.json"
    if legacy_cfg.exists() and not _cfg.CONFIG_FILE.exists():
        try:
            loaded = json.loads(legacy_cfg.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                _cfg.save({k: v for k, v in loaded.items() if k in _cfg.DEFAULTS})
        except (OSError, json.JSONDecodeError, ValueError):
            pass

    cfg = _cfg.load()
    ok, _ = validate_pin_format(raw_pin, cfg)
    if not ok:
        return False

    saved, _ = set_pin(raw_pin, cfg=cfg, auth_file=target_auth, lockout_file=lockout_file)
    if not saved:
        return False

    if not _verify_hash(raw_pin, _read_auth(target_auth) or {}):
        target_auth.unlink(missing_ok=True)
        return False

    legacy_pin_file.unlink(missing_ok=True)
    return True
