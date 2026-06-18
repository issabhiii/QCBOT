"""Live scan event bus for Phase 2 interactive workspace.

Agents emit structured events during a scan. The frontend subscribes via
WebSocket or polls ``GET /scan/{scan_id}``. Events are stored in memory for
reconnects and recent-history replay.
"""

from __future__ import annotations

import contextvars
import threading
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Deque, Dict, List, Optional

from ..logging_config import get_logger

logger = get_logger(__name__)

# Context variable set for the duration of a scan so any agent can emit.
_current_bus: contextvars.ContextVar[Optional["EventBus"]] = contextvars.ContextVar(
    "scan_event_bus", default=None
)

EventCallback = Callable[["ScanEvent"], None]


@dataclass
class ScanEvent:
    """A single live scan event."""

    scan_id: str
    event_type: str
    timestamp: str
    message: str
    payload: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "scan_id": self.scan_id,
            "event_type": self.event_type,
            "timestamp": self.timestamp,
            "message": self.message,
            "payload": self.payload,
        }


@dataclass
class ScanProgress:
    """High-level pipeline progress for the workspace UI."""

    repository_analysis: str = "pending"
    exploration: str = "pending"
    accessibility: str = "pending"
    layout: str = "pending"
    responsive: str = "pending"
    network: str = "pending"
    interaction_testing: str = "pending"
    security: str = "pending"
    performance: str = "pending"
    reporting: str = "pending"

    def to_dict(self) -> Dict[str, str]:
        return {
            "repository_analysis": self.repository_analysis,
            "exploration": self.exploration,
            "accessibility": self.accessibility,
            "layout": self.layout,
            "responsive": self.responsive,
            "network": self.network,
            "interaction_testing": self.interaction_testing,
            "security": self.security,
            "performance": self.performance,
            "reporting": self.reporting,
        }


@dataclass
class ScanState:
    """Mutable in-memory state for an active or recently completed scan."""

    scan_id: str
    report_id: str
    mode: str
    target: str
    status: str = "pending"
    current_page: Optional[str] = None
    current_viewport: Optional[str] = None
    current_screenshot: Optional[str] = None
    current_action: Optional[str] = None
    findings: List[Dict[str, Any]] = field(default_factory=list)
    progress: ScanProgress = field(default_factory=ScanProgress)
    error: Optional[str] = None
    raw_observation_count: int = 0
    suppressed_duplicate_count: int = 0
    normalized_finding_count: int = 0
    ai_review: Dict[str, Any] = field(default_factory=dict)
    deployment_discovery: Dict[str, Any] = field(default_factory=dict)
    console_logs: List[Dict[str, Any]] = field(default_factory=list)
    journey_results: List[Dict[str, Any]] = field(default_factory=list)
    lighthouse_results: List[Dict[str, Any]] = field(default_factory=list)
    browser_matrix: List[Dict[str, Any]] = field(default_factory=list)
    device_matrix: List[Dict[str, Any]] = field(default_factory=list)
    accessibility_summary: Dict[str, Any] = field(default_factory=dict)
    security_summary: Dict[str, Any] = field(default_factory=dict)
    content_summary: Dict[str, Any] = field(default_factory=dict)
    content_suggestions: List[Dict[str, Any]] = field(default_factory=list)
    qc_sections: Dict[str, Any] = field(default_factory=dict)
    visual_suggestions: List[Dict[str, Any]] = field(default_factory=list)
    diagnostic_findings: List[Dict[str, Any]] = field(default_factory=list)
    raw_observation_findings: List[Dict[str, Any]] = field(default_factory=list)
    content_findings: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self, events: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        return {
            "scan_id": self.scan_id,
            "report_id": self.report_id,
            "mode": self.mode,
            "target": self.target,
            "status": self.status,
            "current_page": self.current_page,
            "current_viewport": self.current_viewport,
            "current_screenshot": self.current_screenshot,
            "current_action": self.current_action,
            "findings": self.findings,
            "progress": self.progress.to_dict(),
            "events": events or [],
            "error": self.error,
            "raw_observation_count": self.raw_observation_count,
            "suppressed_duplicate_count": self.suppressed_duplicate_count,
            "normalized_finding_count": self.normalized_finding_count,
            "ai_review": self.ai_review,
            "deployment_discovery": self.deployment_discovery,
            "console_logs": self.console_logs,
            "journey_results": self.journey_results,
            "lighthouse_results": self.lighthouse_results,
            "browser_matrix": self.browser_matrix,
            "device_matrix": self.device_matrix,
            "accessibility_summary": self.accessibility_summary,
            "security_summary": self.security_summary,
            "content_summary": self.content_summary,
            "content_suggestions": self.content_suggestions,
            "qc_sections": self.qc_sections,
            "visual_suggestions": self.visual_suggestions,
            "diagnostic_findings": self.diagnostic_findings,
            "raw_observation_findings": self.raw_observation_findings,
            "content_findings": self.content_findings,
        }


# Event types that must survive deque eviction (always included in get_events).
_PINNED_EVENT_TYPES = frozenset(
    {
        "scan_completed",
        "scan_failed",
        "scan_started",
        "report_generated",
        "ai_review_completed",
        "ai_review_partial",
        "ai_review_failed",
        "phase_completed",
    }
)


class EventBus:
    """Per-scan event emitter with in-memory history and subscriber callbacks."""

    def __init__(self, scan_id: str, max_events: int = 1000) -> None:
        self.scan_id = scan_id
        self._max_events = max_events
        self._events: Deque[ScanEvent] = deque(maxlen=max_events)
        self._pinned: List[ScanEvent] = []
        self._listeners: List[EventCallback] = []
        self._lock = threading.Lock()

    def emit(
        self,
        event_type: str,
        message: str,
        payload: Optional[Dict[str, Any]] = None,
    ) -> ScanEvent:
        event = ScanEvent(
            scan_id=self.scan_id,
            event_type=event_type,
            timestamp=datetime.now(timezone.utc).isoformat(),
            message=message,
            payload=payload or {},
        )
        with self._lock:
            self._events.append(event)
            if event_type in _PINNED_EVENT_TYPES:
                self._pinned.append(event)
                if len(self._pinned) > 50:
                    self._pinned = self._pinned[-50:]
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(event)
            except Exception as exc:  # noqa: BLE001
                logger.debug("Event listener error: %s", exc)
        return event

    def subscribe(self, callback: EventCallback) -> None:
        with self._lock:
            self._listeners.append(callback)

    def unsubscribe(self, callback: EventCallback) -> None:
        with self._lock:
            if callback in self._listeners:
                self._listeners.remove(callback)

    def get_events(self, since_index: int = 0) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._events)
            pinned = list(self._pinned)
        if since_index == 0 and pinned:
            seen = {id(e) for e in items}
            merged = items + [e for e in pinned if id(e) not in seen]
            merged.sort(key=lambda e: e.timestamp)
            return [e.to_dict() for e in merged]
        return [e.to_dict() for e in items[since_index:]]

    def event_count(self) -> int:
        with self._lock:
            return len(self._events)


class ScanRegistry:
    """Global registry of active scan buses and state."""

    def __init__(self) -> None:
        self._buses: Dict[str, EventBus] = {}
        self._states: Dict[str, ScanState] = {}
        self._lock = threading.Lock()

    def create(
        self,
        scan_id: str,
        report_id: str,
        mode: str,
        target: str,
    ) -> tuple[EventBus, ScanState]:
        bus = EventBus(scan_id)
        state = ScanState(
            scan_id=scan_id,
            report_id=report_id,
            mode=mode,
            target=target,
            status="running",
        )
        with self._lock:
            self._buses[scan_id] = bus
            self._states[scan_id] = state
        return bus, state

    def get_bus(self, scan_id: str) -> Optional[EventBus]:
        with self._lock:
            return self._buses.get(scan_id)

    def get_state(self, scan_id: str) -> Optional[ScanState]:
        with self._lock:
            return self._states.get(scan_id)

    def remove(self, scan_id: str) -> None:
        with self._lock:
            self._buses.pop(scan_id, None)
            self._states.pop(scan_id, None)


# Module-level singleton used by the API layer.
scan_registry = ScanRegistry()


def set_active_bus(bus: Optional[EventBus]) -> contextvars.Token:
    """Set the event bus for the current execution context."""
    return _current_bus.set(bus)


def reset_active_bus(token: contextvars.Token) -> None:
    _current_bus.reset(token)


def get_active_bus() -> Optional[EventBus]:
    return _current_bus.get()


def emit_scan_event(
    event_type: str,
    message: str,
    payload: Optional[Dict[str, Any]] = None,
) -> Optional[ScanEvent]:
    """Emit an event on the active scan bus, if any."""
    bus = get_active_bus()
    if bus is None:
        return None
    return bus.emit(event_type, message, payload)


def update_scan_state(**kwargs: Any) -> None:
    """Update fields on the active scan state."""
    bus = get_active_bus()
    if bus is None:
        return
    state = scan_registry.get_state(bus.scan_id)
    if state is None:
        return
    for key, value in kwargs.items():
        if hasattr(state, key):
            setattr(state, key, value)
