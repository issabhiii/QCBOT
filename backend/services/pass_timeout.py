"""Run QC pipeline phases with a hard timeout."""

from __future__ import annotations

import concurrent.futures
from typing import TYPE_CHECKING, Any, Callable, Optional, Tuple, TypeVar

if TYPE_CHECKING:
    from .event_bus import EventBus

T = TypeVar("T")


def run_with_timeout(
    fn: Callable[[], T],
    timeout_sec: float,
    label: str,
    bus: Optional["EventBus"] = None,
) -> Tuple[Optional[T], Optional[str]]:
    """Execute *fn* in a worker thread; return (result, error_message).

    When *bus* is provided the active scan event bus is bound inside the worker
    so ``emit_scan_event`` / ``update_scan_state`` work during timed phases.
    """

    def _run_in_context() -> T:
        token = None
        if bus is not None:
            from .event_bus import reset_active_bus, set_active_bus

            token = set_active_bus(bus)
        try:
            return fn()
        finally:
            if token is not None:
                from .event_bus import reset_active_bus

                reset_active_bus(token)

    with concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="qa-pass") as pool:
        future = pool.submit(_run_in_context)
        try:
            return future.result(timeout=timeout_sec), None
        except concurrent.futures.TimeoutError:
            return None, f"{label} took too long (>{int(timeout_sec)}s) — skipped"
        except Exception as exc:  # noqa: BLE001
            return None, f"{label} failed: {exc}"
