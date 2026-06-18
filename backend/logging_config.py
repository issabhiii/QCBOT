"""Logging configuration shared across the platform.

A single ``configure_logging`` entry point keeps log formatting consistent
between the API process, background test runs and the unit-test suite.
"""

from __future__ import annotations

import logging
import sys
from typing import Optional

_CONFIGURED = False
_LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def configure_logging(level: int = logging.INFO) -> None:
    """Configure root logging once for the whole process."""
    global _CONFIGURED
    if _CONFIGURED:
        return

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter(_LOG_FORMAT, datefmt=_DATE_FORMAT))

    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()
    root.addHandler(handler)

    # Third-party noise reduction.
    for noisy in ("urllib3", "asyncio", "httpx", "git"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    _CONFIGURED = True


def get_logger(name: Optional[str] = None) -> logging.Logger:
    """Return a configured logger, ensuring logging is initialised."""
    configure_logging()
    return logging.getLogger(name if name else "qa_agent")
