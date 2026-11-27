"""Structured rotating JSONL logging for PinLock."""
import datetime
import json
import logging
import logging.handlers
import os

from . import config as _cfg

_STANDARD_RECORD_ATTRS = frozenset({
    "name", "msg", "args", "levelname", "levelno",
    "pathname", "filename", "module", "exc_info", "exc_text",
    "stack_info", "lineno", "funcName", "created", "msecs",
    "relativeCreated", "thread", "threadName", "processName",
    "process", "message", "taskName",
})


class _PrivateRotatingFileHandler(logging.handlers.RotatingFileHandler):
    """RotatingFileHandler that creates and rotates files with mode 0600."""

    def _open(self):
        fd = os.open(self.baseFilename, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        os.chmod(self.baseFilename, 0o600)
        return os.fdopen(fd, self.mode, encoding=self.encoding)

    def doRollover(self) -> None:
        super().doRollover()
        for idx in range(1, self.backupCount + 1):
            rotated = f"{self.baseFilename}.{idx}"
            if os.path.exists(rotated):
                os.chmod(rotated, 0o600)


class _JsonFormatter(logging.Formatter):
    """Format each LogRecord as a single JSON line."""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.datetime.fromtimestamp(
            record.created, tz=datetime.timezone.utc
        ).isoformat()
        obj: dict[str, object] = {
            "ts": ts,
            "level": record.levelname,
            "event": record.getMessage(),
        }
        for k, v in record.__dict__.items():
            if k not in _STANDARD_RECORD_ATTRS:
                obj[k] = v
        return json.dumps(obj, default=str)


class StructuredLogger:
    """Ergonomic wrapper supporting keyword structured fields."""

    def __init__(self, logger: logging.Logger):
        self._logger = logger

    def _log(self, level: int, event: str, **kwargs: object) -> None:
        self._logger.log(level, event, extra=kwargs, stacklevel=2)

    def info(self, event: str, **kwargs: object) -> None:
        self._log(logging.INFO, event, **kwargs)

    def warning(self, event: str, **kwargs: object) -> None:
        self._log(logging.WARNING, event, **kwargs)

    def error(self, event: str, **kwargs: object) -> None:
        self._log(logging.ERROR, event, **kwargs)


def get_logger(cfg: dict | None = None) -> StructuredLogger:
    """Return a structured rotating logger writing to ~/.config/pinlock/pinlock.log."""
    cfg = cfg or _cfg.load()
    logger = logging.getLogger("pinlock")
    max_bytes = int(cfg.get("log_max_bytes", _cfg.DEFAULTS["log_max_bytes"]))
    backup_count = int(cfg.get("log_backup_count", _cfg.DEFAULTS["log_backup_count"]))

    if logger.handlers:
        handler = logger.handlers[0]
        if isinstance(handler, _PrivateRotatingFileHandler):
            handler.maxBytes = max_bytes
            handler.backupCount = backup_count
        return StructuredLogger(logger)

    _cfg.ensure_config_dir()
    handler = _PrivateRotatingFileHandler(
        _cfg.LOG_FILE,
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding="utf-8",
    )
    handler.setFormatter(_JsonFormatter())
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return StructuredLogger(logger)


def read_recent_events(limit: int = 30) -> list[dict]:
    """Return up to `limit` newest log entries, newest first."""
    if not _cfg.LOG_FILE.exists():
        return []
    try:
        lines = _cfg.LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    events: list[dict] = []
    for line in reversed(lines[-limit:]):
        try:
            item = json.loads(line)
            if isinstance(item, dict):
                events.append(item)
        except json.JSONDecodeError:
            continue
    return events
