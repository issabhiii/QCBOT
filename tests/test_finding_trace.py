"""Tests for finding trace logging and debug artifacts."""

import json
from pathlib import Path

import pytest

from backend.config import REPORTS_DIR
from backend.models import Finding, FindingType, Severity
from backend.services.finding_trace import FindingTraceCollector, start_trace, stop_trace, get_trace
from backend.services.finding_normalizer import normalize_findings


@pytest.fixture(autouse=True)
def _clear_trace():
    stop_trace()
    yield
    stop_trace()


def test_trace_logs_raw_observation_and_saves_summary(tmp_path, monkeypatch):
    monkeypatch.setattr("backend.services.finding_trace.REPORTS_DIR", tmp_path)
    collector = start_trace("trace001", "https://example.com")
    finding = Finding(
        type=FindingType.ACCESSIBILITY,
        severity=Severity.HIGH,
        title="Form control missing label",
        description="test",
        page_url="https://example.com",
        selector="input#email",
        evidence={"detector": "test", "creation_reason": "unit test"},
    )
    collector.log_raw_observation(finding, detector="test", reason="unit test")
    path = collector.save()
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    assert data["report_id"] == "trace001"
    assert data["counts"]["raw_observations"] == 1
    assert data["raw_observations"][0]["selector"] == "input#email"
    assert "outer_html_snippet" not in data["raw_observations"][0]


def test_trace_verbose_includes_dom_snippet(tmp_path, monkeypatch):
    monkeypatch.setattr("backend.services.finding_trace.REPORTS_DIR", tmp_path)
    collector = FindingTraceCollector("trace002", "https://example.com", verbose=True)
    finding = Finding(
        type=FindingType.ACCESSIBILITY,
        severity=Severity.HIGH,
        title="Test",
        description="d",
        evidence={"html": "<input type='text'>", "detector": "test"},
    )
    collector.log_raw_observation(finding, detector="test", reason="verbose")
    entry = collector.raw_observations[0]
    assert "outer_html_snippet" in entry


def test_sanity_check_evidence_mismatch():
    collector = FindingTraceCollector("x", "https://example.com", verbose=False)
    finding = Finding(
        type=FindingType.ACCESSIBILITY,
        severity=Severity.HIGH,
        title="Form control missing label",
        description="d",
        page_url="https://example.com/page",
        evidence={
            "annotated_screenshot_path": "rpt/shot.png",
            "screenshot_page_url": "https://example.com/page",
        },
    )
    collector.run_sanity_checks([finding])
    assert any("EVIDENCE_MISMATCH" in w for w in collector.warnings)


def test_normalizer_emits_suppression_trace():
    start_trace("norm001", "https://example.com")
    trace = get_trace()
    a = Finding(
        type=FindingType.ACCESSIBILITY,
        severity=Severity.HIGH,
        title="Form control missing label",
        description="d",
        page_url="https://example.com/a",
        selector="input#a",
    )
    b = Finding(
        type=FindingType.ACCESSIBILITY,
        severity=Severity.HIGH,
        title="Form control missing label",
        description="d",
        page_url="https://example.com/b",
        selector="input#a",
    )
    result = normalize_findings([a, b])
    assert result["unique_finding_count"] == 1
    assert trace is not None
    assert any(s["suppression_reason"] == "dedup_merge" for s in trace.suppressed_findings)
