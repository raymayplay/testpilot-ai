"""Logging configuration.

Uses the standard library so log records integrate with Uvicorn and any
log shipper. Source code under analysis is never logged — only metadata
(filename, sizes, durations) — to avoid leaking customer code into logs.
"""

from __future__ import annotations

import logging
import sys

_LOG_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"


def configure_logging(level: str = "INFO") -> None:
    """Configure the root ``testpilot`` logger idempotently."""
    logger = logging.getLogger("testpilot")
    logger.setLevel(level)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter(_LOG_FORMAT))
        logger.addHandler(handler)
    logger.propagate = False


def get_logger(name: str) -> logging.Logger:
    """Return a child logger under the ``testpilot`` namespace."""
    return logging.getLogger(f"testpilot.{name}")
