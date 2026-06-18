"""Run a single atomic task with a hard timeout — skip and continue on expiry."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Callable, Optional, TypeVar

if TYPE_CHECKING:
    from .event_bus import EventBus

from .pass_timeout import run_with_timeout

logger = logging.getLogger(__name__)

T = TypeVar("T")


def run_timed_task(
    label: str,
    fn: Callable[[], T],
    *,
    bus: Optional["EventBus"] = None,
    timeout_sec: Optional[float] = None,
) -> Optional[T]:
    """Run *fn* with a per-task timeout. Returns None and emits ``task_timeout`` on expiry."""
    from ..config import QC_CONFIG
    from .event_bus import emit_scan_event, get_active_bus

    limit = timeout_sec if timeout_sec is not None else QC_CONFIG.pass_timeout_seconds
    active_bus = bus or get_active_bus()
    result, err = run_with_timeout(fn, limit, label, bus=active_bus)
    if err:
        logger.warning("Task timed out: %s", err)
        emit_scan_event("task_timeout", err, {"task": label})
        return None
    return result
