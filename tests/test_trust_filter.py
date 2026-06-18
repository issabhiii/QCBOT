"""Tests for trust filter."""

from backend.models import Finding, FindingType, Severity
from backend.services.trust_filter import apply_trust_filter, should_report_finding


def test_low_confidence_suppressed():
    f = Finding(
        type=FindingType.RESPONSIVE,
        severity=Severity.MEDIUM,
        title="Element extends beyond viewport",
        description="maybe",
        confidence_level="needs_review",
        evidence={"overflow_px": 5},
    )
    assert not should_report_finding(f)


def test_certain_finding_passes():
    f = Finding(
        type=FindingType.FUNCTIONAL,
        severity=Severity.HIGH,
        title="Non-functional interactive element",
        description="dead button",
        confidence_level="certain",
        selector="button.buy",
        evidence={"overflow_px": 30, "bounding_box": {"x": 0, "y": 0, "width": 100, "height": 40}},
    )
    assert should_report_finding(f)


def test_trust_filter_partitions():
    trusted, suppressed = apply_trust_filter([
        Finding(
            type=FindingType.RESPONSIVE,
            severity=Severity.MEDIUM,
            title="Element extends beyond viewport",
            description="x",
            confidence_level="needs_review",
            evidence={"overflow_px": 5},
        ),
        Finding(
            type=FindingType.NETWORK,
            severity=Severity.CRITICAL,
            title="Page returned HTTP 500",
            description="x",
            confidence_level="certain",
            evidence={"status": 500},
        ),
    ])
    assert len(trusted) == 1
    assert len(suppressed) == 1
