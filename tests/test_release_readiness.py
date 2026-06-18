"""Tests for release readiness classification and executive summaries."""

from backend.models import Finding, FindingType, Severity
from backend.services.release_readiness import (
    ReleaseBucket,
    ReleaseRecommendation,
    apply_impact_severity,
    apply_release_readiness,
    classify_release_bucket,
    compute_release_recommendation,
)


def test_network_finding_is_production_defect():
    f = Finding(
        type=FindingType.NETWORK,
        severity=Severity.HIGH,
        title="Broken link",
        description="404",
    )
    assert classify_release_bucket(f) == ReleaseBucket.PRODUCTION_DEFECT


def test_accessibility_finding_is_accessibility_bucket():
    f = Finding(
        type=FindingType.ACCESSIBILITY,
        severity=Severity.HIGH,
        title="Form control missing label",
        description="No label",
    )
    assert classify_release_bucket(f) == ReleaseBucket.ACCESSIBILITY


def test_missing_label_demoted_to_low():
    f = Finding(
        type=FindingType.ACCESSIBILITY,
        severity=Severity.HIGH,
        title="Form control missing label",
        description="x",
    )
    bucket = classify_release_bucket(f)
    assert apply_impact_severity(f, bucket) == Severity.LOW


def test_duplicate_id_routed_to_compliance():
    f = Finding(
        type=FindingType.ACCESSIBILITY,
        severity=Severity.LOW,
        title="Duplicate element id",
        description="dup",
        evidence={"developer_appendix": True},
    )
    assert classify_release_bucket(f) == ReleaseBucket.COMPLIANCE


def test_release_readiness_separates_buckets():
    findings = [
        Finding(type=FindingType.NETWORK, severity=Severity.HIGH, title="Broken link", description="x"),
        Finding(type=FindingType.ACCESSIBILITY, severity=Severity.HIGH, title="Image missing alt text", description="x"),
        Finding(type=FindingType.CONTENT, severity=Severity.MEDIUM, title="Placeholder content", description="x"),
    ]
    result = apply_release_readiness(findings)
    assert len(result.production_defects) == 1
    assert len(result.accessibility_findings) == 1
    assert result.summary["production_defects"] == 1


def test_release_recommendation_not_ready_on_critical():
    findings = [
        Finding(type=FindingType.NETWORK, severity=Severity.CRITICAL, title="Page returned HTTP 500", description="x"),
    ]
    result = apply_release_readiness(findings)
    assert result.summary["release_recommendation"] == ReleaseRecommendation.NOT_READY.value
    assert result.summary["can_ship"] is False


def test_release_recommendation_ready_with_no_defects():
    result = apply_release_readiness([])
    assert result.summary["release_recommendation"] == ReleaseRecommendation.READY.value
    assert result.summary["can_ship"] is True


def test_a11y_noise_does_not_affect_recommendation():
    findings = [
        Finding(type=FindingType.ACCESSIBILITY, severity=Severity.HIGH, title="Image missing alt text", description="x")
        for _ in range(20)
    ]
    result = apply_release_readiness(findings)
    assert result.summary["accessibility_findings"] == 20
    assert result.summary["production_defects"] == 0
    assert result.summary["release_recommendation"] == ReleaseRecommendation.READY.value


def test_journey_failure_blocks_ship():
    result = apply_release_readiness([], journey_results=[{"status": "failed"}])
    assert result.summary["journey_failures"] == 1
    assert result.summary["release_recommendation"] == ReleaseRecommendation.NOT_READY.value


def test_compute_release_recommendation_ready_with_risks():
    findings = [
        Finding(type=FindingType.FUNCTIONAL, severity=Severity.HIGH, title="Non-functional interactive element", description="x"),
    ]
    assert compute_release_recommendation(findings) == ReleaseRecommendation.READY_WITH_RISKS
