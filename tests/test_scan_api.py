"""Tests for Phase 2 scan API."""

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.models import RunStatus
from backend.services.event_bus import scan_registry


@pytest.fixture()
def client():
    return TestClient(main.app)


def test_scan_endpoint_starts(client, monkeypatch):
    ran = {}

    def fake_async(scan_id, mode, target, special_tests=None, **kwargs):
        ran["scan_id"] = scan_id
        ran["mode"] = mode
        ran["target"] = target
        ran["special_tests"] = special_tests
        ran.update(kwargs)

    monkeypatch.setattr(main.scan_service, "run_scan_async", fake_async)

    resp = client.post("/scan", json={"mode": "url", "target": "http://127.0.0.1:5173/"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "started"
    assert body["scan_id"] == body["report_id"]
    assert body["events_url"] == f"/ws/scan/{body['scan_id']}"
    assert ran["mode"] == "url"


def test_scan_endpoint_validation(client):
    resp = client.post("/scan", json={"mode": "url", "target": "not-a-url"})
    assert resp.status_code == 422


def test_get_scan_state(client):
    scan_id, _ = main.scan_service.start_scan("url", "http://example.com")
    resp = client.get(f"/scan/{scan_id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["scan_id"] == scan_id
    assert data["status"] == "running"
    assert "progress" in data


def test_get_scan_not_found(client):
    assert client.get("/scan/does-not-exist-xyz").status_code == 404


def test_v1_test_url_still_works(client, monkeypatch):
    def fake_run_url(url, report):
        report.status = RunStatus.COMPLETED
        return report

    monkeypatch.setattr(main.orchestrator, "run_url", fake_run_url)
    resp = client.post("/test-url", json={"url": "https://example.com"})
    assert resp.status_code == 200
    assert resp.json()["mode"] == "url"


def test_api_lists_scan_endpoint(client):
    resp = client.get("/api")
    assert "/scan" in resp.json()["endpoints"]


def test_websocket_receives_events(client):
    scan_id, _ = main.scan_service.start_scan("url", "http://example.com")
    bus = scan_registry.get_bus(scan_id)
    assert bus is not None
    bus.emit("page_scanning", "Test event")

    with client.websocket_connect(f"/ws/scan/{scan_id}") as ws:
        msg = ws.receive_json()
        assert msg["event_type"] in ("scan_started", "page_scanning")
