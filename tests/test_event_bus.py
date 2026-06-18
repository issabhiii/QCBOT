"""Tests for the Phase 2 event bus."""

from backend.services.event_bus import EventBus, ScanRegistry, emit_scan_event, set_active_bus, reset_active_bus


def test_event_bus_emits_and_stores():
    bus = EventBus("scan-1")
    event = bus.emit("scan_started", "Scan started", {"target": "http://x"})
    assert event.scan_id == "scan-1"
    assert event.event_type == "scan_started"
    events = bus.get_events()
    assert len(events) == 1
    assert events[0]["message"] == "Scan started"


def test_event_bus_since_index():
    bus = EventBus("scan-2")
    bus.emit("a", "first")
    bus.emit("b", "second")
    bus.emit("c", "third")
    assert len(bus.get_events(since_index=1)) == 2


def test_scan_registry_create_and_get():
    reg = ScanRegistry()
    bus, state = reg.create("s1", "r1", "url", "http://x")
    assert reg.get_bus("s1") is bus
    assert reg.get_state("s1") is state
    assert state.target == "http://x"


def test_context_emit():
    bus = EventBus("ctx-1")
    token = set_active_bus(bus)
    try:
        emit_scan_event("page_scanning", "Opening page", {"url": "http://x"})
    finally:
        reset_active_bus(token)
    assert len(bus.get_events()) == 1


def test_subscriber_callback():
    bus = EventBus("sub-1")
    received = []
    bus.subscribe(lambda e: received.append(e.event_type))
    bus.emit("issue_found", "Found issue")
    assert received == ["issue_found"]
