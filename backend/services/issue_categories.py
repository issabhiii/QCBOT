"""Mutually exclusive issue categories for executive reporting.

Replaces legacy buckets (production_defect, business_risk, accessibility,
compliance) with signal-focused categories that engineering managers can scan
in under five minutes.
"""

from __future__ import annotations

import enum
from typing import Any, Dict, List, Optional

from ..models import Finding, FindingType, Severity


class IssueCategory(str, enum.Enum):
    FUNCTIONAL = "functional"
    RESPONSIVE = "responsive"
    PERFORMANCE = "performance"
    SECURITY = "security"
    ACCESSIBILITY = "accessibility"
    INFORMATIONAL = "informational"


_CATEGORY_LABELS = {
    IssueCategory.FUNCTIONAL: "Functional",
    IssueCategory.RESPONSIVE: "Responsive",
    IssueCategory.PERFORMANCE: "Performance",
    IssueCategory.SECURITY: "Security",
    IssueCategory.ACCESSIBILITY: "Accessibility",
    IssueCategory.INFORMATIONAL: "Informational",
}

_INFORMATIONAL_MARKERS = (
    "missing alt",
    "missing aria",
    "accessible name",
    "missing label",
    "missing page title",
    "missing document title",
    "missing document language",
    "heading",
    "landmark",
    "best practice",
    "seo",
    "metadata",
    "needs review",
    "excessive vertical gap",
    "overlapping content blocks",
)

_PERFORMANCE_MARKERS = (
    "slow page load",
    "lighthouse",
    "large bundle",
    "slow asset",
    "lcp",
    "cls",
    "fid",
    "tti",
)


def classify_issue_category(finding: Finding) -> IssueCategory:
    """Assign exactly one category per finding."""
    title = finding.title.lower()
    ftype = finding.type
    bucket = (finding.release_bucket or "").lower()

    if ftype == FindingType.ACCESSIBILITY or bucket == "accessibility":
        return IssueCategory.ACCESSIBILITY

    if ftype == FindingType.SECURITY or "secret" in title or "security header" in title:
        return IssueCategory.SECURITY

    if ftype == FindingType.LIGHTHOUSE or any(m in title for m in _PERFORMANCE_MARKERS):
        return IssueCategory.PERFORMANCE

    if ftype in (FindingType.RESPONSIVE, FindingType.LAYOUT) or "overflow" in title or "clipped" in title:
        return IssueCategory.RESPONSIVE

    if ftype in (FindingType.FUNCTIONAL, FindingType.JOURNEY, FindingType.NETWORK, FindingType.CONSOLE):
        if any(m in title for m in _INFORMATIONAL_MARKERS):
            return IssueCategory.INFORMATIONAL
        return IssueCategory.FUNCTIONAL

    if ftype == FindingType.CONTENT:
        return IssueCategory.INFORMATIONAL

    if ftype == FindingType.VISUAL_SUGGESTION or bucket == "compliance":
        return IssueCategory.INFORMATIONAL

    if bucket == "business_risk":
        if ftype == FindingType.SECURITY:
            return IssueCategory.SECURITY
        return IssueCategory.INFORMATIONAL

    if any(m in title for m in _INFORMATIONAL_MARKERS):
        return IssueCategory.INFORMATIONAL

    return IssueCategory.FUNCTIONAL


def categorize_findings(findings: List[Finding]) -> Dict[str, List[Finding]]:
    """Group findings into mutually exclusive category buckets."""
    buckets: Dict[str, List[Finding]] = {cat.value: [] for cat in IssueCategory}
    for finding in findings:
        cat = classify_issue_category(finding)
        finding.evidence = {**(finding.evidence or {}), "issue_category": cat.value}
        buckets[cat.value].append(finding)
    for cat in buckets:
        buckets[cat].sort(key=lambda f: (-f.severity.weight, f.title.lower()))
    return buckets


def build_category_summary(
    production: List[Finding],
    accessibility: List[Finding],
    informational: List[Finding],
) -> Dict[str, Any]:
    """Build executive category counts for the report."""
    all_findings = list(production) + list(accessibility) + list(informational)
    buckets = categorize_findings(all_findings)
    return {
        "labels": _CATEGORY_LABELS,
        "counts": {cat: len(buckets[cat.value]) for cat in IssueCategory},
        "critical_high": {
            cat.value: sum(1 for f in buckets[cat.value] if f.severity in (Severity.CRITICAL, Severity.HIGH))
            for cat in IssueCategory
            if cat not in (IssueCategory.ACCESSIBILITY, IssueCategory.INFORMATIONAL)
        },
    }


def readiness_label(score: int) -> str:
    if score >= 95:
        return "Excellent"
    if score >= 85:
        return "Good"
    if score >= 70:
        return "Needs Attention"
    if score >= 50:
        return "Significant Issues"
    return "Release Risk"
