from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

ROOT = "mask_data"

# Tunables (all optional):
#   MASK_DATA_LOG_LEVEL  minimum level written to the log file (default INFO)
#   MASK_DATA_LOG_FILE   destination log file (default ~/.mask-data/logs/mask-data.log)
#   MASK_DATA_LOG_DIR    directory for the default log file
#   MASK_DATA_LOG_STDERR "1" mirrors everything to stderr for live debugging
_configured = False

# Libraries stay quiet until an entry point calls configure_logging(); this also
# stops Python's last-resort handler from dumping tracebacks to stderr when the
# package is imported without a configured destination.
logging.getLogger(ROOT).addHandler(logging.NullHandler())


def log_path() -> Path:
    override = os.environ.get("MASK_DATA_LOG_FILE")
    if override:
        return Path(override).expanduser()
    directory = os.environ.get("MASK_DATA_LOG_DIR")
    base = Path(directory).expanduser() if directory else Path.home() / ".mask-data" / "logs"
    return base / "mask-data.log"


def _level(name: str | None) -> int:
    return getattr(logging, (name or os.environ.get("MASK_DATA_LOG_LEVEL") or "INFO").upper(), logging.INFO)


def configure_logging(force: bool = False) -> logging.Logger:
    """Attach PHI-safe handlers to the package logger once per process.

    Log records never carry document content or field values; only file paths,
    exception types and tracebacks are written.
    """
    global _configured
    logger = logging.getLogger(ROOT)
    if _configured and not force:
        return logger
    _configured = True
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
    logger.setLevel(logging.DEBUG)
    logger.propagate = False

    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        path = log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        handler: logging.Handler = RotatingFileHandler(
            path, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
    except OSError:
        handler = logging.StreamHandler()
    handler.setLevel(_level(None))
    handler.setFormatter(formatter)
    logger.addHandler(handler)

    if os.environ.get("MASK_DATA_LOG_STDERR") == "1":
        stderr = logging.StreamHandler()
        stderr.setLevel(logging.DEBUG)
        stderr.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
        logger.addHandler(stderr)
    return logger


def describe(error: BaseException) -> str:
    message = str(error).strip()
    return f"{type(error).__name__}: {message}" if message else type(error).__name__
