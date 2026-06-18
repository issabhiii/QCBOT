"""Developer-only findings — never affect release recommendation or executive summary."""

from __future__ import annotations

from typing import List, Tuple

from ..models import Finding, FindingType

_DEVELOPER_TITLES = frozenset(
    {
        "Duplicate element id",
        "Direct URL refresh/deep-linking not supported",
        "React/framework warning",
        "Hidden content block detected",
    }
)

_DEVELOPER_TITLE_MARKERS = (
    "duplicate element id",
    "deep-link",
    "deeplink",
    "framework warning",
    "hydration",
    "missing document language",
    "missing document title",
    "missing page title",
    "missing security header",
    "heading structure",
    "landmark",
)


def is_developer_appendix_finding(finding: Finding) -> bool:
    """True when a finding is implementation detail, not a user-facing defect."""
    if finding.evidence.get("developer_appendix"):
        return True
    if finding.title in _DEVELOPER_TITLES:
        return True
    title = finding.title.lower()
    if any(marker in title for marker in _DEVELOPER_TITLE_MARKERS):
        return True
    if finding.type == FindingType.STATIC_CODE and finding.severity.value in ("LOW", "INFO"):
        return True
    return False


def partition_developer_appendix(findings: List[Finding]) -> Tuple[List[Finding], List[Finding]]:
    """Split developer appendix findings from production candidates."""
    production: List[Finding] = []
    appendix: List[Finding] = []
    for finding in findings:
        if is_developer_appendix_finding(finding):
            finding.evidence = {**(finding.evidence or {}), "developer_appendix": True}
            appendix.append(finding)
        else:
            production.append(finding)
    return production, appendix
