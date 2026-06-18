"""Release readiness classification and executive summaries."""

from __future__ import annotations

import copy
import enum
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ..logging_config import get_logger
from ..models import Finding, FindingType, Severity

logger = get_logger(__name__)


class ReleaseBucket(str, enum.Enum):
    PRODUCTION_DEFECT = "production_defect"
    BUSINESS_RISK = "business_risk"
    ACCESSIBILITY = "accessibility"
    COMPLIANCE = "compliance"


class ReleaseRecommendation(str, enum.Enum):
    READY = "Ready"
    READY_WITH_RISKS = "Ready With Risks"
    NOT_READY = "Not Ready"


@dataclass
class ReleaseReadinessResult:
    production_defects: List[Finding] = field(default_factory=list)
    business_risks: List[Finding] = field(default_factory=list)
    accessibility_findings: List[Finding] = field(default_factory=list)
    compliance_notes: List[Finding] = field(default_factory=list)
    summary: Dict[str, Any] = field(default_factory=dict)


_COMPLIANCE_TITLE_MARKERS = (
    "excessive vertical gap",
    "overlapping content blocks",
    "slow page load",
    "missing page title",
    "missing document title",
    "missing document language",
    "react/framework warning",
    "download link unreachable",
    "missing security header",
    "security header",
    "heading",
    "landmark",
    "best practice",
)

_DECORATIVE_ALT_MARKERS = (
    "decorative",
    "presentation",
    'alt=""',
    "role=\"presentation\"",
    "role='presentation'",
)

_A11Y_LABEL_MARKERS = ("label", "alt", "accessible name", "aria")
_A11Y_STRUCTURE_MARKERS = ("landmark", "heading", "contrast", "aria")


def apply_release_readiness(
    findings: List[Finding],
    *,
    journey_results: Optional[List[Dict[str, Any]]] = None,
) -> ReleaseReadinessResult:
    journey_results = journey_results or []
    journey_failed = sum(1 for j in journey_results if j.get("status") == "failed")

    production: List[Finding] = []
    business: List[Finding] = []
    accessibility: List[Finding] = []
    compliance: List[Finding] = []

    for raw in findings:
        finding = copy.deepcopy(raw)
        bucket = classify_release_bucket(finding)
        finding.release_bucket = bucket.value
        finding.severity = apply_impact_severity(finding, bucket)
        if bucket == ReleaseBucket.PRODUCTION_DEFECT:
            production.append(finding)
        elif bucket == ReleaseBucket.BUSINESS_RISK:
            business.append(finding)
        elif bucket == ReleaseBucket.ACCESSIBILITY:
            accessibility.append(finding)
        else:
            compliance.append(finding)

    summary = build_release_executive_summary(
        production,
        business,
        accessibility,
        compliance,
        journey_failed=journey_failed,
    )

    logger.info(
        "Release readiness: production=%d business=%d a11y=%d compliance=%d recommendation=%s",
        len(production),
        len(business),
        len(accessibility),
        len(compliance),
        summary.get("release_recommendation"),
    )

    return ReleaseReadinessResult(
        production_defects=_sort_findings(production),
        business_risks=_sort_findings(business),
        accessibility_findings=_sort_findings(accessibility),
        compliance_notes=_sort_findings(compliance),
        summary=summary,
    )


def classify_release_bucket(finding: Finding) -> ReleaseBucket:
    title = finding.title.lower()
    ftype = finding.type

    if finding.evidence.get("developer_appendix"):
        return ReleaseBucket.COMPLIANCE

    if ftype == FindingType.VISUAL_SUGGESTION:
        return ReleaseBucket.COMPLIANCE

    if any(marker in title for marker in _COMPLIANCE_TITLE_MARKERS):
        return ReleaseBucket.COMPLIANCE

    if ftype == FindingType.CONTENT:
        return ReleaseBucket.BUSINESS_RISK

    if ftype == FindingType.SECURITY:
        if finding.severity == Severity.CRITICAL or "exposed secret" in title or "sensitive data" in title:
            return ReleaseBucket.PRODUCTION_DEFECT
        if "header" in title:
            return ReleaseBucket.COMPLIANCE
        return ReleaseBucket.BUSINESS_RISK

    if ftype == FindingType.STATIC_CODE:
        if finding.severity in (Severity.CRITICAL, Severity.HIGH) and "secret" in title.lower():
            return ReleaseBucket.PRODUCTION_DEFECT
        return ReleaseBucket.BUSINESS_RISK

    if ftype == FindingType.LIGHTHOUSE:
        return ReleaseBucket.COMPLIANCE

    if ftype == FindingType.ACCESSIBILITY:
        if finding.title == "Duplicate element id":
            return ReleaseBucket.COMPLIANCE
        return ReleaseBucket.ACCESSIBILITY

    if ftype == FindingType.JOURNEY:
        return ReleaseBucket.PRODUCTION_DEFECT

    if ftype in (FindingType.FUNCTIONAL, FindingType.NETWORK, FindingType.CONSOLE):
        if finding.title == "Interactive element — needs review":
            return ReleaseBucket.COMPLIANCE
        return ReleaseBucket.PRODUCTION_DEFECT

    if ftype in (FindingType.RESPONSIVE, FindingType.LAYOUT):
        if title in {"slow page load"}:
            return ReleaseBucket.COMPLIANCE
        if finding.evidence.get("suspected_issue"):
            return ReleaseBucket.COMPLIANCE
        return ReleaseBucket.PRODUCTION_DEFECT

    return ReleaseBucket.COMPLIANCE


def apply_impact_severity(finding: Finding, bucket: ReleaseBucket) -> Severity:
    title = finding.title.lower()
    current = finding.severity

    if bucket == ReleaseBucket.ACCESSIBILITY:
        if finding.title == "Duplicate element id":
            return Severity.INFO
        if _is_decorative_alt_finding(finding):
            return Severity.INFO
        if any(m in title for m in _A11Y_LABEL_MARKERS):
            impact = (finding.evidence or {}).get("impact", "").lower()
            if impact in {"critical", "serious"} and "keyboard" in title:
                return Severity.MEDIUM
            return Severity.LOW
        if any(m in title for m in _A11Y_STRUCTURE_MARKERS):
            return Severity.LOW
        return Severity.LOW

    if bucket == ReleaseBucket.COMPLIANCE:
        return Severity.INFO

    if bucket == ReleaseBucket.BUSINESS_RISK:
        if current == Severity.CRITICAL:
            return Severity.HIGH
        if current == Severity.HIGH:
            return Severity.MEDIUM
        return current

    if title in {"page failed to load", "journey step failed"}:
        return Severity.CRITICAL
    if "http 500" in title or finding.title.startswith("Page returned HTTP 5"):
        return Severity.CRITICAL
    if "hydration error" in title:
        return Severity.CRITICAL
    if "javascript console error" in title:
        return Severity.HIGH
    if "broken image" in title or "broken link" in title:
        return Severity.HIGH
    if "non-functional" in title:
        return Severity.HIGH
    if "overflow" in title or "clipped" in title:
        return Severity.HIGH
    return current


def compute_release_recommendation(
    production: List[Finding],
    journey_failed: int = 0,
) -> ReleaseRecommendation:
    """Plain-language release verdict for non-technical stakeholders."""
    critical = _count_severity(production, Severity.CRITICAL) + journey_failed
    high = _count_severity(production, Severity.HIGH)
    medium = _count_severity(production, Severity.MEDIUM)

    if critical > 0:
        return ReleaseRecommendation.NOT_READY
    if high > 0 or medium >= 3:
        return ReleaseRecommendation.READY_WITH_RISKS
    if medium > 0:
        return ReleaseRecommendation.READY_WITH_RISKS
    return ReleaseRecommendation.READY


def build_release_executive_summary(
    production: List[Finding],
    business: List[Finding],
    accessibility: List[Finding],
    compliance: List[Finding],
    *,
    journey_failed: int = 0,
) -> Dict[str, Any]:
    critical_defects = _count_severity(production, Severity.CRITICAL) + journey_failed
    high_defects = _count_severity(production, Severity.HIGH)
    medium_defects = _count_severity(production, Severity.MEDIUM)

    recommendation = compute_release_recommendation(production, journey_failed)
    can_ship = recommendation == ReleaseRecommendation.READY

    return {
        "release_recommendation": recommendation.value,
        "can_ship": can_ship,
        "ship_verdict": recommendation.value,
        "production_defects": len(production),
        "business_risks": len(business),
        "accessibility_findings": len(accessibility),
        "compliance_notes": len(compliance),
        "critical_defects": critical_defects,
        "high_priority_defects": high_defects,
        "medium_defects": medium_defects,
        "journey_failures": journey_failed,
        "estimated_fix_effort": _estimate_fix_effort(production, business, journey_failed),
        "headline_issue_count": len(production),
        "recommendation_rationale": _recommendation_rationale(
            recommendation, critical_defects, high_defects, medium_defects, journey_failed
        ),
    }


def _recommendation_rationale(
    recommendation: ReleaseRecommendation,
    critical: int,
    high: int,
    medium: int,
    journey_failed: int,
) -> str:
    if recommendation == ReleaseRecommendation.NOT_READY:
        parts = []
        if critical:
            parts.append(f"{critical} critical user-facing defect(s)")
        if journey_failed:
            parts.append(f"{journey_failed} failed user journey(s)")
        return "Not ready: " + ", ".join(parts) + "."
    if recommendation == ReleaseRecommendation.READY_WITH_RISKS:
        return f"Shippable with risks: {high} high and {medium} medium defect(s) remain."
    return "No critical or high-severity user-facing defects detected."


def _estimate_fix_effort(
    production: List[Finding],
    business: List[Finding],
    journey_failed: int,
) -> str:
    weight = (
        _count_severity(production, Severity.CRITICAL) * 4
        + _count_severity(production, Severity.HIGH) * 2
        + _count_severity(production, Severity.MEDIUM)
        + journey_failed * 3
        + min(len(business), 5)
    )
    if weight >= 20:
        return "high"
    if weight >= 8:
        return "medium"
    if weight == 0:
        return "minimal"
    return "low"


def _count_severity(findings: List[Finding], severity: Severity) -> int:
    return sum(1 for f in findings if f.severity == severity)


def _is_decorative_alt_finding(finding: Finding) -> bool:
    title = finding.title.lower()
    html = f"{finding.description} {(finding.evidence or {}).get('html', '')}".lower()
    if "decorative" in title:
        return True
    return any(marker in html for marker in _DECORATIVE_ALT_MARKERS)


def _sort_findings(findings: List[Finding]) -> List[Finding]:
    return sorted(findings, key=lambda f: (-f.severity.weight, f.title.lower()))
