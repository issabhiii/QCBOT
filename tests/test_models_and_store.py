"""Tests for domain models and the SQLite report store."""

from backend.database import ReportStore
from backend.models import (
    Finding,
    FindingType,
    Report,
    RunMode,
    RunStatus,
    Severity,
    new_report_id,
)


def test_severity_ordering():
    assert Severity.CRITICAL.weight > Severity.HIGH.weight > Severity.MEDIUM.weight > Severity.LOW.weight


def test_report_summary_counts():
    report = Report(report_id="r1", mode=RunMode.URL, target="http://x")
    report.findings = [
        Finding(FindingType.NETWORK, Severity.CRITICAL, "a", "d"),
        Finding(FindingType.LAYOUT, Severity.MEDIUM, "b", "d"),
        Finding(FindingType.LAYOUT, Severity.LOW, "c", "d"),
    ]
    summary = report.summary()
    assert summary["total_findings"] == 3
    assert summary["raw_observations"] == 3
    assert summary["critical"] == 1
    assert summary["type_breakdown"]["layout"] == 2


def test_sorted_findings_critical_first():
    report = Report(report_id="r2", mode=RunMode.URL, target="http://x")
    report.findings = [
        Finding(FindingType.LAYOUT, Severity.LOW, "low", "d"),
        Finding(FindingType.NETWORK, Severity.CRITICAL, "crit", "d"),
    ]
    assert report.sorted_findings()[0].severity == Severity.CRITICAL


def test_store_roundtrip(tmp_path):
    store = ReportStore(db_path=tmp_path / "test.db")
    report = Report(report_id=new_report_id(), mode=RunMode.GITHUB, target="repo")
    report.status = RunStatus.COMPLETED
    store.save(report.to_dict())

    fetched = store.get(report.report_id)
    assert fetched is not None
    assert fetched["status"] == "completed"

    recent = store.list_recent()
    assert any(r["report_id"] == report.report_id for r in recent)

    assert store.delete(report.report_id) is True
    assert store.get(report.report_id) is None


def test_finding_to_dict_serialises_enums():
    f = Finding(FindingType.STATIC_CODE, Severity.HIGH, "t", "d", file="a.py", line=5)
    data = f.to_dict()
    assert data["type"] == "static_code"
    assert data["severity"] == "HIGH"
    assert data["file"] == "a.py"
