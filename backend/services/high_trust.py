"""High-trust reporting mode — fewer, evidence-backed objective findings."""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from ..config import QC_CONFIG
from ..logging_config import get_logger
from ..models import Finding, FindingType, Severity

logger = get_logger(__name__)

CONFIDENCE_CERTAIN = "certain"
CONFIDENCE_LIKELY = "likely"
CONFIDENCE_NEEDS_REVIEW = "needs_review"

# Titles that may appear in Objective Issues (high trust).
_OBJECTIVE_TITLE_EXACT = frozenset(
    {
        "Page failed to load",
        "Page returned HTTP 404",
        "Page returned HTTP 500",
        "Broken link",
        "Broken image asset",
        "Multiple broken image assets",
        "Failed network request",
        "Request returned HTTP 404",
        "Request returned HTTP 500",
        "Failed resource in console",
        "JavaScript console error",
        "Hydration error",
        "Slow network request",
        "Images missing alt text",
        "Horizontal overflow on page",
        "Text content may be clipped",
        "Non-functional interactive element",
        "Journey step failed",
    }
)

_OBJECTIVE_TITLE_PREFIX = (
    "Page returned HTTP ",
    "Request returned HTTP ",
    "Broken ",
    "Responsive overflow in ",
    "Possible exposed secret:",
    "Sensitive data logged to console",
    "Multiple broken ",
)

_A11Y_BLOCKER_SUBSTRINGS = (
    "accessible name",
    "alt text",
    "missing alt",
    "form label",
    "label",
    "duplicate element id",
)

_AXE_SERIOUS_IMPACTS = frozenset({"serious", "critical"})

_DEMOTED_TITLES = frozenset(
    {
        "Excessive Vertical Gap",
        "Overlapping content blocks",
        "Slow page load",
        "Missing page title",
        "Missing document title",
        "React/framework warning",
        "Download link unreachable",
    }
)

_SECURITY_HEADER_MARKERS = (
    "missing security header",
    "security header",
)


@dataclass
class HighTrustPartition:
    """Partitioned findings for high-trust reports."""

    objective: List[Finding] = field(default_factory=list)
    diagnostics: List[Finding] = field(default_factory=list)
    suggestions: List[Finding] = field(default_factory=list)
    content_qa: List[Finding] = field(default_factory=list)
    raw_observations: List[Finding] = field(default_factory=list)


def is_high_trust_mode() -> bool:
    return getattr(QC_CONFIG, "report_mode", "high_trust") == "high_trust"


def assign_confidence(finding: Finding) -> str:
    """Assign certain / likely / needs_review."""
    if finding.type == FindingType.CONTENT:
        conf = (finding.evidence or {}).get("confidence")
        if conf == "HIGH":
            return CONFIDENCE_LIKELY
        return CONFIDENCE_NEEDS_REVIEW

    if finding.type == FindingType.SECURITY:
        title = finding.title.lower()
        if finding.severity == Severity.CRITICAL:
            return CONFIDENCE_CERTAIN
        if any(m in title for m in _SECURITY_HEADER_MARKERS):
            return CONFIDENCE_NEEDS_REVIEW
        if "exposed secret" in title or "sensitive data" in title:
            return CONFIDENCE_CERTAIN
        return CONFIDENCE_LIKELY

    if finding.type == FindingType.CONSOLE:
        return CONFIDENCE_CERTAIN

    if finding.type == FindingType.NETWORK:
        if "broken" in finding.title.lower() or "failed" in finding.title.lower():
            return CONFIDENCE_CERTAIN
        return CONFIDENCE_LIKELY

    if finding.type == FindingType.ACCESSIBILITY:
        impact = (finding.evidence or {}).get("impact", "").lower()
        if impact in _AXE_SERIOUS_IMPACTS:
            return CONFIDENCE_CERTAIN
        if finding.title == "Duplicate element id":
            return CONFIDENCE_CERTAIN
        if "missing document language" in finding.title.lower():
            return CONFIDENCE_LIKELY
        return CONFIDENCE_LIKELY

    if finding.type == FindingType.JOURNEY:
        return CONFIDENCE_CERTAIN

    if finding.type == FindingType.LIGHTHOUSE:
        return CONFIDENCE_NEEDS_REVIEW

    if finding.type in (FindingType.RESPONSIVE, FindingType.FUNCTIONAL):
        return CONFIDENCE_LIKELY

    if finding.type == FindingType.VISUAL_SUGGESTION:
        return CONFIDENCE_NEEDS_REVIEW

    return CONFIDENCE_LIKELY


def has_required_evidence(finding: Finding) -> bool:
    """True when finding has reproducible evidence for promotion."""
    ev = finding.evidence or {}
    fr = finding.failure_recording or {}

    if finding.likely_file or finding.file:
        return True

    if finding.screenshot or ev.get("annotated_screenshot_path") or ev.get("screenshot_path"):
        return True

    if fr.get("before_screenshot") or fr.get("before_screenshot_path"):
        return True

    if finding.type == FindingType.NETWORK:
        return bool(
            ev.get("url")
            or ev.get("status")
            or "http" in finding.title.lower()
            or finding.page_url
        )

    if finding.type == FindingType.CONSOLE:
        return bool(finding.description or ev.get("location"))

    if finding.type == FindingType.ACCESSIBILITY:
        return bool(
            ev.get("ruleId")
            or ev.get("id")
            or finding.selector
            or ev.get("nodes")
            or finding.title == "Duplicate element id"
        )

    if finding.type == FindingType.SECURITY:
        return bool(ev.get("pattern") or ev.get("match_redacted") or ev.get("url") or finding.description)

    if finding.type == FindingType.JOURNEY:
        return bool(fr.get("steps") or ev.get("failure_reason") or finding.description)

    if finding.type in (FindingType.RESPONSIVE, FindingType.LAYOUT, FindingType.FUNCTIONAL):
        return bool(ev.get("bounding_box") or finding.selector or ev.get("scrollWidth"))

    if finding.type == FindingType.CONTENT:
        return bool(ev.get("word") or ev.get("issues") or finding.description)

    return bool(finding.description)


def is_high_trust_candidate(finding: Finding) -> bool:
    """Whether finding type/title is eligible for Objective Issues in high trust."""
    if finding.type == FindingType.VISUAL_SUGGESTION:
        return False
    if finding.title in _DEMOTED_TITLES:
        return False
    if finding.title == "Excessive Vertical Gap":
        return False
    if finding.type == FindingType.LIGHTHOUSE:
        return False
    if finding.type == FindingType.LAYOUT:
        return False
    if finding.type == FindingType.CONTENT:
        return False  # routed to Content QA tab

    if finding.type == FindingType.SECURITY:
        title = finding.title.lower()
        if any(m in title for m in _SECURITY_HEADER_MARKERS):
            return False
        if finding.severity not in (Severity.CRITICAL, Severity.HIGH):
            return False
        return True

    if finding.type == FindingType.ACCESSIBILITY:
        return False

    if finding.title in _OBJECTIVE_TITLE_EXACT:
        return True
    if any(finding.title.startswith(p) for p in _OBJECTIVE_TITLE_PREFIX):
        return True

    if finding.type == FindingType.RESPONSIVE:
        allowed = {
            "Horizontal overflow on page",
            "Text content may be clipped",
            "Non-functional interactive element",
        }
        if finding.title in allowed or finding.title.startswith("Responsive overflow in"):
            return True
        if finding.title == "Overlapping content blocks":
            ev = finding.evidence or {}
            return bool(ev.get("clickable") or ev.get("interactive"))
        return False

    if finding.type == FindingType.FUNCTIONAL:
        if finding.title == "Interactive element — needs review":
            return False
        return finding.title in {
            "Page failed to load",
            "Non-functional interactive element",
        }

    if finding.type == FindingType.JOURNEY:
        return True

    if finding.type == FindingType.CONSOLE:
        return finding.title == "JavaScript console error" or finding.title == "Hydration error"

    if finding.type == FindingType.NETWORK:
        return True

    return False


def apply_high_trust_partition(
    findings: List[Finding],
    *,
    visual_suggestions: Optional[List[Finding]] = None,
) -> HighTrustPartition:
    """Split normalized findings into objective / diagnostics / suggestions / raw."""
    if not is_high_trust_mode():
        return HighTrustPartition(
            objective=findings,
            suggestions=visual_suggestions or [],
        )

    result = HighTrustPartition()
    result.suggestions = list(visual_suggestions or [])

    for finding in findings:
        finding.confidence_level = assign_confidence(finding)

        if finding.type == FindingType.VISUAL_SUGGESTION or finding.title == "Excessive Vertical Gap":
            f = copy.deepcopy(finding)
            f.type = FindingType.VISUAL_SUGGESTION
            result.suggestions.append(f)
            result.raw_observations.append(copy.deepcopy(finding))
            continue

        if finding.type == FindingType.LIGHTHOUSE:
            result.diagnostics.append(copy.deepcopy(finding))
            result.raw_observations.append(copy.deepcopy(finding))
            continue

        if finding.type == FindingType.CONTENT:
            f = copy.deepcopy(finding)
            f.confidence_level = CONFIDENCE_NEEDS_REVIEW
            result.content_qa.append(f)
            result.raw_observations.append(copy.deepcopy(finding))
            continue

        if not is_high_trust_candidate(finding):
            result.diagnostics.append(copy.deepcopy(finding))
            result.raw_observations.append(copy.deepcopy(finding))
            continue

        if not has_required_evidence(finding):
            f = copy.deepcopy(finding)
            f.confidence_level = CONFIDENCE_NEEDS_REVIEW
            result.diagnostics.append(f)
            result.raw_observations.append(copy.deepcopy(finding))
            continue

        if finding.confidence_level == CONFIDENCE_NEEDS_REVIEW:
            result.diagnostics.append(copy.deepcopy(finding))
            result.raw_observations.append(copy.deepcopy(finding))
            continue

        result.objective.append(copy.deepcopy(finding))

    logger.info(
        "High-trust partition: %d objective, %d diagnostics, %d suggestions, %d content, %d raw",
        len(result.objective),
        len(result.diagnostics),
        len(result.suggestions),
        len(result.content_qa),
        len(result.raw_observations),
    )
    return result


def group_console_errors(findings: List[Finding]) -> List[Finding]:
    """Roll up repeated console errors into one finding per message signature."""
    errors = [f for f in findings if f.type == FindingType.CONSOLE and f.title == "JavaScript console error"]
    if len(errors) <= 1:
        return findings

    others = [f for f in findings if f not in errors]
    groups: Dict[Tuple[str, str], List[Finding]] = {}
    for f in errors:
        sig = (_console_sig(f), (f.evidence or {}).get("location", ""))
        groups.setdefault(sig, []).append(f)

    rolled: List[Finding] = []
    for group in groups.values():
        if len(group) == 1:
            rolled.append(group[0])
            continue
        primary = copy.deepcopy(group[0])
        pages = sorted({f.page_url for f in group if f.page_url})
        primary.title = "JavaScript console error"
        primary.description = (
            f"Same console error repeated across {len(pages)} page(s) "
            f"({len(group)} occurrences). Sample: {primary.description[:120]}"
        )
        primary.affected_pages = pages
        primary.occurrences = len(group)
        primary.suppressed_duplicates = len(group) - 1
        primary.evidence = {
            **(primary.evidence or {}),
            "grouped": True,
            "occurrence_count": len(group),
        }
        rolled.append(primary)

    return others + rolled


def _console_sig(finding: Finding) -> str:
    text = (finding.description or "")[:200].strip().lower()
    return re.sub(r"\s+", " ", text)
