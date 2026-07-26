"""
logging_setup.py — Structured rotating log setup for facelock.

Each log line is a JSON object on one line (JSONL), making it trivial to
parse with `jq` or any log aggregator:

    {"ts": "2026-07-26T14:01:00+00:00", "event": "verify_start", "camera": 0}
    {"ts": "2026-07-26T14:01:07+00:00", "event": "verify_success"}
    {"ts": "2026-07-26T14:01:20+00:00", "event": "verify_failure", "reason": "timeout"}

Rotation: RotatingFileHandler rolls over at log_max_bytes, keeping
log_backup_count backups (verify.log.1, verify.log.2, ...).

Usage:
    import logging_setup
    log = logging_setup.get_logger(cfg)
    log.info("verify_start", camera=0)
    log.warning("lockout_active", seconds_remaining=28.3)
"""
import datetime
import json
import logging
import logging.handlers
import os

import config as _cfg


class _JsonFormatter(logging.Formatter):
    """Format each LogRecord as a single JSON line."""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.datetime.fromtimestamp(
            record.created, tz=datetime.timezone.utc
        ).isoformat()
        obj = {"ts": ts, "level": record.levelname, "event": record.getMessage()}
        # Merge any extra fields passed via the `extra` kwarg.
        for k, v in record.__dict__.items():
            if k not in (
                "name", "msg", "args", "levelname", "levelno",
                "pathname", "filename", "module", "exc_info", "exc_text",
                "stack_info", "lineno", "funcName", "created", "msecs",
                "relativeCreated", "thread", "threadName", "processName",
                "process", "message", "taskName",
            ):
                obj[k] = v
        return json.dumps(obj, default=str)


class _StructuredLogger:
    """Thin wrapper that makes keyword-extra fields ergonomic."""

    def __init__(self, logger: logging.Logger):
        self._logger = logger

    def _log(self, level: int, event: str, **kwargs):
        self._logger.log(level, event, extra=kwargs, stacklevel=2)

    def debug(self, event: str, **kwargs):
        self._log(logging.DEBUG, event, **kwargs)

    def info(self, event: str, **kwargs):
        self._log(logging.INFO, event, **kwargs)

    def warning(self, event: str, **kwargs):
        self._log(logging.WARNING, event, **kwargs)

    def error(self, event: str, **kwargs):
        self._log(logging.ERROR, event, **kwargs)


def get_logger(cfg: dict) -> _StructuredLogger:
    """
    Build and return a structured logger backed by a RotatingFileHandler.
    Safe to call multiple times — returns the same logger instance.
    """
    logger_name = "facelock"
    logger = logging.getLogger(logger_name)

    # Idempotent: don't add handlers twice.
    if logger.handlers:
        return _StructuredLogger(logger)

    log_path = _cfg.LOG_PATH
    os.makedirs(os.path.dirname(log_path), mode=0o700, exist_ok=True)

    handler = logging.handlers.RotatingFileHandler(
        log_path,
        maxBytes=cfg.get("log_max_bytes", _cfg.DEFAULTS["log_max_bytes"]),
        backupCount=cfg.get("log_backup_count", _cfg.DEFAULTS["log_backup_count"]),
        encoding="utf-8",
    )
    handler.setFormatter(_JsonFormatter())
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    logger.propagate = False

    return _StructuredLogger(logger)
