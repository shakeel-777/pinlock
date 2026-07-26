"""
config.py — Centralized configuration for facelock.

Defaults live here. Any key can be overridden by placing a JSON file at
~/.config/facelock/config.json. Unknown keys in the JSON file are ignored
(forward-compat). Missing keys fall back to defaults silently.

Example ~/.config/facelock/config.json:
    {
        "match_threshold": 0.42,
        "antispoof_threshold": 0.80,
        "timeout": 10.0,
        "camera_index": 0,
        "max_failures": 5,
        "lockout_seconds": 60
    }
"""
import json
import os
import pwd

_HOME = os.environ.get("HOME") or pwd.getpwuid(os.getuid()).pw_dir
CONFIG_DIR = os.path.join(_HOME, ".config", "facelock")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
EMBEDDING_PATH = os.path.join(CONFIG_DIR, "embedding.pkl")
PREDICTOR_PATH = os.path.join(CONFIG_DIR, "shape_predictor_68_face_landmarks.dat")
ANTISPOOF_MODEL_PATH = os.path.join(CONFIG_DIR, "anti_spoof_model.onnx")
LOCKOUT_PATH = os.path.join(CONFIG_DIR, "lockout.json")
LOG_PATH = os.path.join(CONFIG_DIR, "verify.log")

# Eye-aspect-ratio (EAR) blink detection
RIGHT_EYE = list(range(36, 42))
LEFT_EYE = list(range(42, 48))

DEFAULTS = {
    # Camera
    "camera_index": 0,

    # Verification behaviour
    "timeout": 8.0,                  # seconds before giving up
    "match_threshold": 0.38,         # ArcFace cosine similarity (higher = stricter)
    "antispoof_threshold": 0.85,     # MiniFASNet P(live) (higher = stricter)
    "ear_threshold": 0.21,           # EAR below this = eye closed
    "ear_consec_frames": 1,          # closed frames needed to count as a blink
    "min_det_score": 0.5,            # ignore weak detections

    # Lockout / rate-limiting
    "max_failures": 5,               # failed attempts before lockout
    "lockout_seconds": 30,           # how long to lock out after max_failures

    # Logging
    "log_max_bytes": 1_048_576,      # 1 MB per log file
    "log_backup_count": 3,           # keep 3 rotated files
}


def load() -> dict:
    """Return the effective config: DEFAULTS merged with ~/.config/facelock/config.json."""
    cfg = dict(DEFAULTS)
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE) as f:
                overrides = json.load(f)
            if isinstance(overrides, dict):
                for k, v in overrides.items():
                    if k in DEFAULTS:
                        cfg[k] = type(DEFAULTS[k])(v)
        except (json.JSONDecodeError, OSError, ValueError):
            pass  # bad config file → fall back to defaults silently
    return cfg
