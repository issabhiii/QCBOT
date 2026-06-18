"""Tests for issue categories and readiness labels."""

from backend.models import Finding, FindingType, Severity
from backend.services.issue_categories import (
    IssueCategory,
    classify_issue_category,
    readiness_label,
)


def test_missing_alt_is_accessibility_not_functional():
    f = Finding(
        type=FindingType.ACCESSIBILITY,
        severity=Severity.LOW,
        title="Image missing alt text",
        description="x",
    )
    assert classify_issue_category(f) == IssueCategory.ACCESSIBILITY


def test_overflow_is_responsive():
    f = Finding(
        type=FindingType.LAYOUT,
        severity=Severity.HIGH,
        title="Horizontal overflow on page",
        description="x",
    )
    assert classify_issue_category(f) == IssueCategory.RESPONSIVE


def test_dead_button_is_functional():
    f = Finding(
        type=FindingType.FUNCTIONAL,
        severity=Severity.HIGH,
        title="Non-functional interactive element",
        description="x",
    )
    assert classify_issue_category(f) == IssueCategory.FUNCTIONAL


def test_readiness_labels():
    """Legacy score labels retained for backward compatibility in issue_categories."""
    assert readiness_label(98) == "Excellent"
    assert readiness_label(30) == "Release Risk"
