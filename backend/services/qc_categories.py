"""QC priority and category assignment for enterprise findings."""

from __future__ import annotations

from ..models import Finding, FindingType, QCPriority, Severity
from .issue_categories import IssueCategory, build_category_summary, categorize_findings


_P0_TYPES = frozenset(
    {
        FindingType.FUNCTIONAL,
        FindingType.NETWORK,
        FindingType.CONSOLE,
        FindingType.RESPONSIVE,
        FindingType.JOURNEY,
    }
)

_P1_TYPES = frozenset({FindingType.LIGHTHOUSE})

_P2_TYPES = frozenset(
    {
        FindingType.SECURITY,
        FindingType.CONTENT,
        FindingType.STATIC_CODE,
        FindingType.ACCESSIBILITY,
        FindingType.LAYOUT,
    }
)


def assign_qc_priority(finding: Finding) -> str:
    """Return P0/P1/P2 for a finding."""
    if finding.release_bucket == "accessibility":
        return QCPriority.P2.value
    if finding.release_bucket == "compliance":
        return QCPriority.P2.value
    if finding.type == FindingType.VISUAL_SUGGESTION:
        return QCPriority.P2.value
    if finding.type in _P1_TYPES:
        return QCPriority.P1.value
    if finding.type in _P2_TYPES:
        return QCPriority.P2.value
    if finding.type in _P0_TYPES:
        return QCPriority.P0.value
    return QCPriority.P0.value


def is_objective_finding(finding: Finding) -> bool:
    if finding.release_bucket and finding.release_bucket != "production_defect":
        return False
    if finding.type == FindingType.VISUAL_SUGGESTION:
        return False
    if finding.title == "Excessive Vertical Gap":
        return False
    if finding.title == "Overlapping content blocks":
        return False
    if finding.type == FindingType.ACCESSIBILITY:
        return False
    return True


def build_qc_sections(
    findings: list[Finding],
    visual_suggestions: list,
    journey_results: list,
    lighthouse_results: list,
    browser_matrix: list,
    device_matrix: list,
    console_logs: list,
    accessibility_summary: dict,
    security_summary: dict,
    content_summary: dict,
    diagnostic_findings: list | None = None,
    raw_observation_findings: list | None = None,
    content_findings: list | None = None,
    raw_observation_count: int = 0,
    release_summary: dict | None = None,
    business_risk_findings: list | None = None,
    accessibility_findings: list | None = None,
    compliance_findings: list | None = None,
    developer_appendix: list | None = None,
    trust_suppressed: list | None = None,
) -> dict:
    """Build structured QC report sections for the workspace."""
    release = release_summary or {}
    production = [f for f in findings if is_objective_finding(f)]
    p0 = [f for f in production if f.qc_priority == QCPriority.P0.value]

    diagnostics = diagnostic_findings or []
    raw_obs = raw_observation_findings or []
    content_qa = content_findings or []
    business = business_risk_findings or []
    a11y = accessibility_findings or []
    compliance = compliance_findings or []

    informational_objs: list = []

    category_buckets = categorize_findings(production)
    category_summary = build_category_summary(
        production,
        [f for f in a11y if isinstance(f, Finding)] or [],
        informational_objs,
    )

    return {
        "release_readiness": release,
        "issue_categories": category_summary,
        "categorized_findings": {
            cat.value: [
                f.to_dict() if hasattr(f, "to_dict") else f
                for f in category_buckets[cat.value][:30]
            ]
            for cat in IssueCategory
        },
        "executive_summary": {
            "release_recommendation": release.get("release_recommendation", "Ready With Risks"),
            "recommendation_rationale": release.get("recommendation_rationale", ""),
            "can_ship": release.get("can_ship", False),
            "ship_verdict": release.get("ship_verdict", release.get("release_recommendation", "")),
            "production_defects": release.get("production_defects", len(production)),
            "business_risks": release.get("business_risks", len(business)),
            "accessibility_findings": release.get("accessibility_findings", len(a11y)),
            "compliance_notes": release.get("compliance_notes", len(compliance)),
            "critical_defects": release.get("critical_defects", 0),
            "high_priority_defects": release.get("high_priority_defects", 0),
            "medium_defects": release.get("medium_defects", 0),
            "estimated_fix_effort": release.get("estimated_fix_effort", "unknown"),
            "journey_failures": release.get("journey_failures", 0),
            "headline_issue_count": release.get("headline_issue_count", len(production)),
            "category_counts": category_summary.get("counts", {}),
        },
        "bucketed_findings": {
            "production_defects": [f.to_dict() if hasattr(f, "to_dict") else f for f in production[:50]],
            "business_risks": business[:30],
            "accessibility_findings": a11y[:30],
            "compliance_notes": compliance[:30],
        },
        "developer_appendix": {
            "count": len(developer_appendix or []),
            "items": (developer_appendix or [])[:30],
        },
        "trust_suppressed": {
            "count": len(trust_suppressed or []),
            "items": (trust_suppressed or [])[:20],
        },
        "objective_issues": {
            "count": len(production),
            "finding_ids": [f.id for f in production[:50]],
        },
        "journey_results": journey_results,
        "browser_matrix": browser_matrix,
        "device_matrix": device_matrix,
        "lighthouse": lighthouse_results,
        "accessibility": accessibility_summary,
        "console_logs_count": len(console_logs),
        "security_exposure": security_summary,
        "content_qa": content_summary,
        "diagnostics": {
            "count": len(diagnostics),
            "items": diagnostics[:100],
        },
        "raw_observations": {
            "count": raw_observation_count or len(raw_obs),
            "items": raw_obs[:50],
            "collapsed": True,
        },
        "content_findings": {
            "count": len(content_qa),
            "items": content_qa[:30],
        },
        "visual_suggestions": {
            "count": len(visual_suggestions),
            "enabled": bool(visual_suggestions),
        },
        "compatibility_and_journeys": {"count": len(p0)},
        "security_and_content": {
            "security_count": len([f for f in business if isinstance(f, dict) and f.get("type") == "security"]),
            "content_count": len(content_qa),
        },
    }
