"""Speed-invariant keystroke rhythm cadence engine for RhythmTap unlock mode."""
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from . import auth as _auth
from . import config as _cfg
from . import lockout as _lockout
from . import logging_setup as _log

MIN_TAPS = 4
MAX_TAPS = 16
MIN_GAP_S = 0.025
MAX_GAP_S = 4.0
MIN_TOTAL_S = 0.25
MIN_CONTRAST_RATIO = 1.40

_DISALLOWED_KEYS = frozenset({
    "Return",
    "KP_Enter",
    "Escape",
    "BackSpace",
    "Delete",
    "Tab",
    "ISO_Left_Tab",
    "Caps_Lock",
    "Num_Lock",
    "Scroll_Lock",
    "Control_L",
    "Control_R",
    "Alt_L",
    "Alt_R",
    "Super_L",
    "Super_R",
    "Meta_L",
    "Meta_R",
    "Shift_L",
    "Shift_R",
})

_KEY_LABELS = {
    "space": "Space",
    "KP_Space": "Space",
    "comma": ",",
    "period": ".",
    "slash": "/",
    "semicolon": ";",
    "apostrophe": "'",
    "minus": "-",
    "equal": "=",
}


def normalize_key_name(key_name: str | None) -> str | None:
    """Validate and normalize a GDK keyval name allowed for RhythmTap input."""
    if not isinstance(key_name, str):
        return None
    name = key_name.strip()
    if not name or name in _DISALLOWED_KEYS:
        return None
    if name == "KP_Space":
        return "space"
    if len(name) > 32 or any(ch.isspace() for ch in name):
        return None
    if len(name) == 1 and name.isalpha():
        return name.lower()
    return name


def key_display_name(key_name: str | None) -> str:
    """Return compact human-readable key badge label."""
    norm = normalize_key_name(key_name) or "space"
    if norm in _KEY_LABELS:
        return _KEY_LABELS[norm]
    if len(norm) == 1:
        return norm.upper()
    return norm.replace("_", " ")


def timestamps_to_intervals(timestamps: Sequence[float]) -> tuple[list[float], str | None]:
    """Convert raw monotonic tap timestamps into validated positive inter-tap intervals."""
    if len(timestamps) < MIN_TAPS:
        return [], f"Tap at least {MIN_TAPS} beats."
    if len(timestamps) > MAX_TAPS:
        return [], f"Keep rhythm within {MAX_TAPS} beats."

    intervals: list[float] = []
    for prev, curr in zip(timestamps, timestamps[1:]):
        gap = float(curr) - float(prev)
        if gap < MIN_GAP_S:
            return [], "Tap slightly clearer between beats."
        if gap > MAX_GAP_S:
            return [], "Pause between beats was too long."
        intervals.append(gap)

    total = sum(intervals)
    if total < MIN_TOTAL_S:
        return [], "Rhythm was too short."
    return intervals, None


def validate_cadence(intervals: Sequence[float]) -> tuple[bool, str]:
    """Reject monotonous equal-spaced beats that are trivially guessable."""
    if len(intervals) < MIN_TAPS - 1:
        return False, f"Tap at least {MIN_TAPS} beats."
    lo = min(intervals)
    hi = max(intervals)
    if lo <= 0.0:
        return False, "Invalid tap timing."
    if (hi / lo) < MIN_CONTRAST_RATIO:
        return False, "Add a pause contrast (mix quick taps and a short pause)."
    return True, ""


def _normalize_intervals(intervals: Sequence[float]) -> tuple[list[float], float]:
    total = float(sum(intervals))
    return [float(d) / total for d in intervals], total


def match_intervals(
    candidate: Sequence[float],
    ref_ratios: Sequence[float],
    ref_total: float,
    *,
    strict: bool = False,
) -> tuple[bool, float, str]:
    """Compare candidate intervals against stored normalized cadence ratios."""
    if len(candidate) != len(ref_ratios):
        return False, 0.0, "Wrong rhythm"

    cand_ratios, cand_total = _normalize_intervals(candidate)
    tempo_lo, tempo_hi = (0.55, 1.85) if strict else (0.40, 2.50)
    if ref_total <= 0 or cand_total < ref_total * tempo_lo or cand_total > ref_total * tempo_hi:
        return False, 0.0, "Wrong rhythm"

    abs_diffs = [abs(c - r) for c, r in zip(cand_ratios, ref_ratios)]
    rel_diffs = [abs(c - r) / max(r, 0.06) for c, r in zip(cand_ratios, ref_ratios)]
    mean_rel = sum(rel_diffs) / len(rel_diffs)
    max_rel = max(rel_diffs)
    max_abs = max(abs_diffs)

    similarity = max(0.0, min(100.0, (1.0 - mean_rel * 1.45) * 100.0))

    if strict:
        ok = mean_rel <= 0.20 and max_rel <= 0.34 and max_abs <= 0.10
    else:
        ok = mean_rel <= 0.26 and max_rel <= 0.42 and max_abs <= 0.12

    return ok, round(similarity, 1), ("Unlocked" if ok else "Wrong rhythm")


def _read_rhythm(rhythm_file: Path | None = None) -> dict | None:
    target = rhythm_file or _cfg.RHYTHM_FILE
    if not target.exists():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        ratios = data.get("ratios")
        total_s = data.get("total_seconds")
        key_name = normalize_key_name(data.get("trigger_key"))
        if (
            isinstance(ratios, list)
            and len(ratios) >= MIN_TAPS - 1
            and len(ratios) <= MAX_TAPS - 1
            and all(isinstance(v, (int, float)) and v > 0 for v in ratios)
            and isinstance(total_s, (int, float))
            and float(total_s) >= MIN_TOTAL_S
            and key_name is not None
        ):
            return {
                "trigger_key": key_name,
                "ratios": [float(v) for v in ratios],
                "total_seconds": float(total_s),
                "taps": len(ratios) + 1,
            }
    except (OSError, json.JSONDecodeError, ValueError, TypeError):
        pass
    return None


def is_rhythm_configured(rhythm_file: Path | None = None) -> bool:
    """Return True if a valid RhythmTap template is stored."""
    return _read_rhythm(rhythm_file) is not None


def get_rhythm_info(rhythm_file: Path | None = None) -> dict | None:
    """Return safe public metadata (trigger key and tap count) without timing ratios."""
    data = _read_rhythm(rhythm_file)
    if not data:
        return None
    return {
        "trigger_key": data["trigger_key"],
        "key_label": key_display_name(data["trigger_key"]),
        "taps": data["taps"],
        "total_seconds": round(data["total_seconds"], 2),
    }


def enroll_rhythm(
    take1_timestamps: Sequence[float],
    take2_timestamps: Sequence[float],
    *,
    trigger_key: str = "space",
    cfg: dict | None = None,
    rhythm_file: Path | None = None,
    lockout_file: Path | None = None,
    config_file: Path | None = None,
    activate: bool = True,
) -> tuple[bool, float, str]:
    """Validate two recorded takes, average ratios, and persist to rhythm.json (mode 0600)."""
    norm_key = normalize_key_name(trigger_key)
    if norm_key is None:
        return False, 0.0, "Selected key is reserved. Pick Space or another character key."

    i1, err1 = timestamps_to_intervals(take1_timestamps)
    if err1:
        return False, 0.0, err1
    ok_ent, ent_msg = validate_cadence(i1)
    if not ok_ent:
        return False, 0.0, ent_msg

    i2, err2 = timestamps_to_intervals(take2_timestamps)
    if err2:
        return False, 0.0, f"Take 2: {err2}"

    if len(i1) != len(i2):
        return False, 0.0, f"Beat count mismatch ({len(i1) + 1} vs {len(i2) + 1}). Repeat the same beats."

    r1, tot1 = _normalize_intervals(i1)
    ok_pair, sim, _ = match_intervals(i2, r1, tot1, strict=True)
    if not ok_pair:
        return False, sim, f"Rhythms did not match closely ({sim:.0f}%). Try Take 2 again."

    r2, tot2 = _normalize_intervals(i2)
    avg = [(a + b) * 0.5 for a, b in zip(r1, r2)]
    s_avg = sum(avg)
    merged = [round(v / s_avg, 6) for v in avg]
    avg_total = round((tot1 + tot2) * 0.5, 4)

    target = rhythm_file or _cfg.RHYTHM_FILE
    payload = {
        "algo": "norm_cadence_v1",
        "trigger_key": norm_key,
        "ratios": merged,
        "total_seconds": avg_total,
    }
    _cfg.atomic_write_json(target, payload)
    _lockout.record_success(lockout_file)
    if activate and (config_file is not None or rhythm_file is None):
        _cfg.save({"auth_mode": "rhythm"}, config_file=config_file)
    _log.get_logger(cfg).info("rhythm_updated", taps=len(merged) + 1, key=norm_key, consistency=sim)
    return True, sim, f"Rhythm saved ({sim:.0f}% match, {len(merged) + 1} beats)."


def verify_rhythm(
    timestamps: Sequence[float],
    *,
    key_name: str | None = None,
    app_name: str = "app",
    cfg: dict | None = None,
    rhythm_file: Path | None = None,
    lockout_file: Path | None = None,
) -> _auth.VerifyResult:
    """Verify candidate tap rhythm atomically under shared lockout flock."""
    cfg = cfg or _cfg.load()
    logger = _log.get_logger(cfg)
    lock_target = lockout_file or _cfg.LOCKOUT_FILE

    with _lockout.state_lock(lock_target):
        locked, remaining = _lockout.is_locked_out_unlocked(cfg, lock_target)
        if locked:
            logger.warning("rhythm_locked_out", app=app_name, seconds_remaining=round(remaining, 1))
            return _auth.VerifyResult(
                ok=False,
                reason=f"Locked out — wait {int(remaining) + 1}s",
                locked_out=True,
                seconds_remaining=remaining,
                failures=int(cfg["max_failures"]),
                remaining_attempts=0,
            )

        data = _read_rhythm(rhythm_file)
        if data is None:
            return _auth.VerifyResult(ok=False, reason="No Rhythm configured.")

        key_ok = True
        if key_name is not None:
            key_ok = normalize_key_name(key_name) == data["trigger_key"]

        intervals, err = timestamps_to_intervals(timestamps)
        matched = False
        sim = 0.0
        if key_ok and err is None:
            matched, sim, _ = match_intervals(intervals, data["ratios"], data["total_seconds"], strict=False)

        if matched:
            _lockout.record_success_unlocked(lock_target)
            logger.info("rhythm_unlocked", app=app_name, similarity=sim)
            return _auth.VerifyResult(ok=True, reason="Unlocked")

        failures, locked_now, secs = _lockout.record_failure_unlocked(cfg, lock_target)
        max_failures = int(cfg["max_failures"])
        left = max(0, max_failures - failures)
        logger.warning("rhythm_failed", app=app_name, failures=failures, locked_out=locked_now, similarity=sim)
        if locked_now:
            return _auth.VerifyResult(
                ok=False,
                reason=f"Too many attempts — wait {int(secs) + 1}s",
                locked_out=True,
                seconds_remaining=secs,
                failures=failures,
                remaining_attempts=0,
            )
        return _auth.VerifyResult(
            ok=False,
            reason=f"Wrong rhythm ({left} attempts left)" if left > 0 else "Wrong rhythm",
            locked_out=False,
            failures=failures,
            remaining_attempts=left,
        )


def status_snapshot(
    *,
    cfg: dict | None = None,
    rhythm_file: Path | None = None,
    lockout_file: Path | None = None,
) -> dict[str, object]:
    """Return lockscreen/CLI status metadata without exposing private cadence ratios."""
    cfg = cfg or _cfg.load()
    info = get_rhythm_info(rhythm_file)
    locked, remaining = _lockout.is_locked_out(cfg, lockout_file)
    return {
        "configured": info is not None,
        "active": info is not None and cfg.get("auth_mode") == "rhythm",
        "trigger_key": info["trigger_key"] if info else "space",
        "key_label": info["key_label"] if info else "Space",
        "stealth": bool(cfg.get("rhythm_stealth", True)),
        "auto_submit_ms": int(cfg.get("rhythm_auto_submit_ms", 950)),
        "locked_out": locked,
        "seconds_remaining": round(remaining, 1) if locked else 0.0,
    }


def cli_main(argv: Sequence[str] | None = None) -> int:
    """Headless JSON verification bridge for GNOME Shell lockscreen integration."""
    args = list(sys.argv[1:] if argv is None else argv)
    if "--status" in args:
        sys.stdout.write(json.dumps(status_snapshot()) + "\n")
        return 0

    try:
        payload = json.loads(sys.stdin.read() or "{}")
        timestamps = payload.get("timestamps", [])
        key_name = payload.get("key_name")
        app_name = str(payload.get("app_name") or "gnome-lockscreen")
        if not isinstance(timestamps, list):
            raise ValueError("invalid timestamps")
        res = verify_rhythm([float(t) for t in timestamps], key_name=key_name, app_name=app_name)
        out = {
            "ok": res.ok,
            "reason": res.reason,
            "locked_out": res.locked_out,
            "seconds_remaining": round(res.seconds_remaining, 1),
            "remaining_attempts": res.remaining_attempts,
        }
    except (ValueError, TypeError, json.JSONDecodeError):
        out = {
            "ok": False,
            "reason": "Invalid rhythm payload.",
            "locked_out": False,
            "seconds_remaining": 0.0,
            "remaining_attempts": 0,
        }
    sys.stdout.write(json.dumps(out) + "\n")
    return 0 if out["ok"] else 1
