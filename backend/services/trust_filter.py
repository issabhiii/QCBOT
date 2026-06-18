"""Final trustworthiness gate — suppress low-confidence findings."""

from __future__ import annotations

from typing import List, Tuple

from ..logging_config import get_logger
from ..models import Finding, FindingType, Severity

logger = get_logger(__name__)

CONFIDENCE_THRESHOLD = 0.8

_CONFIDENCE_SCORES = {
    "certain": 1.0,
    "likely": 0.65,
    "needs_review": 0.35,
    "suspected_issue": 0.45,
}


def confidence_score(finding: Finding) -> float:
    """Numeric confidence 0–1 for gating."""
    level = (finding.confidence_level or "").lower()
    if level in _CONFIDENCE_SCORES:
        return _CONFIDENCE_SCORES[level]
    if finding.ai_confidence is not None:
        return float(finding.ai_confidence)
    if finding.type in (FindingType.JOURNEY, FindingType.FUNCTIONAL) and finding.severity == Severity.CRITICAL:
        return 1.0
    if finding.title.startswith("Page returned HTTP 5"):
        return 1.0
    if finding.title == "Non-functional interactive element":
        return 0.9
    return 0.7


def has_strong_evidence(finding: Finding) -> bool:
    """Evidence must clearly support the finding."""
    ev = finding.evidence or {}
    if ev.get("developer_appendix"):
        return False
    if ev.get("skip_screenshot") or ev.get("dom_only"):
        return finding.type in (FindingType.CONSOLE, FindingType.NETWORK)

    if finding.type in (FindingType.RESPONSIVE, FindingType.LAYOUT):
        overflow = ev.get("overflow_px")
        if overflow is not None and int(overflow) <= 20:
            return False
        if ev.get("invalid_metrics"):
            return False

    if finding.type == FindingType.NETWORK and finding.title == "Broken image asset":
        if not ev.get("verified_broken"):
            return False

    has_visual = bool(
        ev.get("crop_path")
        or ev.get("annotated_screenshot_path")
        or ev.get("bounding_box")
        or finding.selector
    )
    if finding.type in (FindingType.RESPONSIVE, FindingType.LAYOUT) and not has_visual:
        return False

    return bool(finding.description or ev.get("url") or finding.selector)


def should_report_finding(finding: Finding) -> bool:
    """When in doubt, do not report."""
    if finding.evidence.get("developer_appendix"):
        return False
    if finding.evidence.get("suppressed"):
        return False

    score = confidence_score(finding)
    detectors = int(finding.evidence.get("detector_agreement") or 0)

    if detectors >= 2:
        return has_strong_evidence(finding)
    if score >= CONFIDENCE_THRESHOLD:
        return has_strong_evidence(finding)
    return False


def apply_trust_filter(findings: List[Finding]) -> Tuple[List[Finding], List[Finding]]:
    """Return (trusted, suppressed) findings."""
    trusted: List[Finding] = []
    suppressed: List[Finding] = []
    for finding in findings:
        if should_report_finding(finding):
            trusted.append(finding)
        else:
            finding.evidence = {**(finding.evidence or {}), "suppressed": True, "suppression_reason": "trust_filter"}
            suppressed.append(finding)
    logger.info("Trust filter: %d trusted, %d suppressed", len(trusted), len(suppressed))
    return trusted, suppressed
