"""Tests for network timing interpretation and slow API detection."""

from backend.agents.testing_agent import TestingAgent
from backend.config import Thresholds
from backend.models import FindingType, NetworkRequest, PageCapture, Severity


def test_slow_fetch_request_detected():
    page = PageCapture(
        url="http://127.0.0.1:5173/",
        status=200,
        network_requests=[
            NetworkRequest(
                url="http://127.0.0.1:5173/api/metrics",
                method="GET",
                status=200,
                resource_type="fetch",
                duration_ms=2800,
            )
        ],
    )
    findings = TestingAgent(Thresholds(slow_request_ms=2000)).run([page])
    slow = [f for f in findings if f.title == "Slow network request"]
    assert slow
    assert "2800ms" in slow[0].description
    assert "/api/metrics" in slow[0].description
    assert slow[0].type == FindingType.NETWORK
    assert slow[0].severity == Severity.MEDIUM


def test_fast_fetch_request_ignored():
    page = PageCapture(
        url="http://127.0.0.1:5173/",
        status=200,
        network_requests=[
            NetworkRequest(
                url="http://127.0.0.1:5173/api/metrics",
                method="GET",
                status=200,
                resource_type="fetch",
                duration_ms=120,
            )
        ],
    )
    findings = TestingAgent(Thresholds(slow_request_ms=2000)).run([page])
    assert not any(f.title == "Slow network request" for f in findings)


def test_slow_document_not_flagged_as_slow_request():
    page = PageCapture(
        url="http://127.0.0.1:5173/",
        status=200,
        load_time_ms=5000,
        network_requests=[
            NetworkRequest(
                url="http://127.0.0.1:5173/",
                method="GET",
                status=200,
                resource_type="document",
                duration_ms=5000,
            )
        ],
    )
    findings = TestingAgent(Thresholds(slow_request_ms=2000, slow_load_ms=4000)).run([page])
    assert any(f.title == "Slow page load" for f in findings)
    assert not any(f.title == "Slow network request" for f in findings)


def test_network_request_duration_preserved():
    req = NetworkRequest(url="http://x/a", duration_ms=123.4, resource_type="fetch", status=200)
    assert req.duration_ms == 123.4
