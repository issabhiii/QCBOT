"""Finding normalization and deduplication.

Raw observations from the testing pipeline often repeat the same underlying
defect across pages, viewports, and child elements. This module collapses those
repeats into unique, developer-friendly findings while preserving counts.
"""

from __future__ import annotations

import copy
import re
from collections import defaultdict
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

from ..config import QC_CONFIG
from ..logging_config import get_logger
from ..models import Finding, FindingType, PageCapture, Severity
from .finding_trace import get_trace

logger = get_logger(__name__)

# Document-level issues that should appear once globally, not per route.
_GLOBAL_DOCUMENT_TITLES = frozenset(
    {
        "Missing document language",
        "Missing document title",
    }
)

# Secondary noise on HTTP 404 shells — attached to the primary 404 finding.
_SECONDARY_ON_404_TITLES = frozenset(
    {
        "Missing page title",
        "Missing document title",
        "Missing document language",
    }
)

_GENERIC_SELECTORS = frozenset(
    {
        "body",
        "html",
        "main",
        "div#root",
        "#root",
        "div.app-shell",
        "div.container",
        "main.app-main",
    }
)

_MIN_OVERLAP_AREA = 100


def normalize_findings(
    raw_findings: List[Finding],
    pages: Optional[List[PageCapture]] = None,
) -> Dict[str, Any]:
    """Collapse raw findings into unique findings with aggregation metadata.

    Returns:
        dict with keys ``unique_findings``, ``raw_observation_count``,
        ``unique_finding_count``, and ``suppressed_count``.
    """
    pages = pages or []
    raw_count = len(raw_findings)
    if not raw_findings:
        return {
            "unique_findings": [],
            "raw_observation_count": 0,
            "unique_finding_count": 0,
            "suppressed_count": 0,
        }

    urls_404 = _collect_404_urls(pages, raw_findings)
    primary_404_by_url = _index_primary_404_findings(raw_findings, urls_404)

    active: List[Finding] = []
    suppressed_secondary: List[Finding] = []

    for finding in raw_findings:
        if _is_secondary_404_artifact(finding, urls_404, primary_404_by_url):
            suppressed_secondary.append(finding)
            primary = primary_404_by_url.get(finding.page_url or "")
            if primary and finding.id not in primary.related_findings:
                primary.related_findings.append(finding.id)
            trace = get_trace()
            if trace:
                trace.log_suppression(
                    original_finding_id=primary.id if primary else finding.id,
                    suppressed_finding_id=finding.id,
                    suppression_reason="404_shell_artifact",
                    parent_group_id=primary.id if primary else None,
                    same_page=True,
                    same_bug_type=False,
                    original=primary,
                    suppressed=finding,
                )
            continue
        active.append(finding)

    active, overflow_suppressed = _suppress_descendant_overflow_findings(active)
    suppressed_secondary.extend(overflow_suppressed)

    groups: Dict[Tuple[Any, ...], List[Finding]] = defaultdict(list)
    for finding in active:
        groups[_dedup_key(finding)].append(finding)

    unique: List[Finding] = []
    merged_count = 0
    trace = get_trace()
    for group in groups.values():
        merged = _merge_group(group)
        unique.append(merged)
        if len(group) > 1:
            merged_count += len(group) - 1
            if trace:
                for item in group:
                    if item.id == merged.id:
                        continue
                    trace.log_suppression(
                        original_finding_id=merged.id,
                        suppressed_finding_id=item.id,
                        suppression_reason="dedup_merge",
                        parent_group_id=merged.id,
                        same_selector=(item.selector == merged.selector) if item.selector else None,
                        same_bug_type=item.type == merged.type,
                        same_page=(item.page_url == merged.page_url) if item.page_url else None,
                        original=merged,
                        suppressed=item,
                    )

    suppressed_count = len(suppressed_secondary) + merged_count

    unique.sort(key=lambda f: (-f.severity.weight, f.type.value, f.title))

    from .high_trust import group_console_errors

    unique = group_console_errors(unique)
    min_broken = 2 if QC_CONFIG.group_broken_assets else 4
    unique = _rollup_broken_assets(unique, min_count=min_broken)

    logger.info(
        "Normalized %d raw observations -> %d unique findings (%d suppressed)",
        raw_count,
        len(unique),
        suppressed_count,
    )

    if trace:
        trace.log_normalized(unique)

    return {
        "unique_findings": unique,
        "raw_observation_count": raw_count,
        "unique_finding_count": len(unique),
        "suppressed_count": suppressed_count,
    }


# --------------------------------------------------------------------------- #
# 404 secondary suppression
# --------------------------------------------------------------------------- #
def _collect_404_urls(pages: List[PageCapture], findings: List[Finding]) -> Set[str]:
    urls: Set[str] = set()
    for page in pages:
        if page.status is not None and page.status >= 404:
            urls.add(_normalize_url(page.url))
    for finding in findings:
        if finding.page_url and _is_primary_404_finding(finding):
            urls.add(_normalize_url(finding.page_url))
    return urls


def _is_primary_404_finding(finding: Finding) -> bool:
    if finding.type != FindingType.NETWORK:
        return False
    title = finding.title.lower()
    return "404" in title and "page returned" in title


def _index_primary_404_findings(
    findings: List[Finding], urls_404: Set[str]
) -> Dict[str, Finding]:
    indexed: Dict[str, Finding] = {}
    for finding in findings:
        if not finding.page_url:
            continue
        url = _normalize_url(finding.page_url)
        if url not in urls_404:
            continue
        if _is_primary_404_finding(finding) and url not in indexed:
            indexed[url] = finding
    return indexed


def _is_secondary_404_artifact(
    finding: Finding,
    urls_404: Set[str],
    primary_404_by_url: Dict[str, Finding],
) -> bool:
    if not finding.page_url:
        return False
    url = _normalize_url(finding.page_url)
    if url not in urls_404:
        return False

    if _is_primary_404_finding(finding):
        return False

    if finding.title in _SECONDARY_ON_404_TITLES:
        return True

    if finding.type == FindingType.ACCESSIBILITY:
        return True

    if finding.type == FindingType.CONSOLE and _console_mentions_404(finding):
        return True

    if (
        finding.type == FindingType.NETWORK
        and "404" in finding.title.lower()
        and finding.page_url
        and _normalize_url(finding.page_url) in primary_404_by_url
        and finding.id != primary_404_by_url[_normalize_url(finding.page_url)].id
    ):
        return True

    return False


def _console_mentions_404(finding: Finding) -> bool:
    text = f"{finding.title} {finding.description}".lower()
    return "404" in text or "not found" in text


# --------------------------------------------------------------------------- #
# Dedup keys
# --------------------------------------------------------------------------- #
def _dedup_key(finding: Finding) -> Tuple[Any, ...]:
    ftype = finding.type.value

    if finding.type == FindingType.STATIC_CODE:
        return (
            ftype,
            finding.file or "",
            finding.line or 0,
            finding.title,
        )

    if finding.type == FindingType.CONSOLE:
        return (
            ftype,
            _console_signature(finding),
            (finding.evidence or {}).get("location", ""),
        )

    if finding.title in _GLOBAL_DOCUMENT_TITLES:
        return (ftype, finding.title)

    if finding.title == "Duplicate element id":
        el_id = (finding.evidence or {}).get("id", "")
        return (ftype, finding.title, el_id)

    selector = _normalize_selector(finding.selector or "")

    if finding.type in (FindingType.RESPONSIVE, FindingType.LAYOUT):
        if finding.title == "Horizontal overflow on page":
            return (ftype, finding.title, finding.viewport or "")
        if finding.title == "Element extends beyond viewport":
            return (ftype, finding.title, selector)
        if finding.title == "Excessive Vertical Gap":
            return (ftype, finding.title, _normalize_url(finding.page_url or ""))
        if finding.title == "Text content may be clipped":
            return (ftype, finding.title, selector)
        if finding.title == "Overlapping content blocks":
            ov = finding.evidence or {}
            pair = tuple(sorted([ov.get("a", ""), ov.get("b", "")]))
            return (ftype, finding.title, _normalize_url(finding.page_url or ""), pair)

    if finding.type == FindingType.ACCESSIBILITY:
        kind = _accessibility_issue_kind(finding)
        if kind in ("missing_label", "missing_alt", "missing_accessible_name"):
            return (ftype, kind)
        if selector:
            return (ftype, kind, selector)

    if selector and finding.type in (FindingType.ACCESSIBILITY, FindingType.RESPONSIVE):
        return (ftype, finding.title, selector)

    if finding.type == FindingType.NETWORK:
        url = (finding.evidence or {}).get("url") or finding.description
        if finding.title == "Broken image asset":
            return (ftype, finding.title, _normalize_request_url(str(url)))
        return (ftype, finding.title, _normalize_request_url(str(url)))

    if finding.type == FindingType.FUNCTIONAL and finding.title == "Non-functional interactive element":
        return (ftype, finding.title, _normalize_selector(finding.selector or ""), _normalize_url(finding.page_url or ""))

    return (ftype, finding.title, _normalize_url(finding.page_url or ""), selector)


def _console_signature(finding: Finding) -> str:
    text = finding.description[:300].strip().lower()
    text = re.sub(r"\s+", " ", text)
    return text


def _accessibility_issue_kind(finding: Finding) -> str:
    title = finding.title.lower()
    if "accessible name" in title or "aria-label" in finding.description.lower():
        return "missing_accessible_name"
    if "alt" in title:
        return "missing_alt"
    if "label" in title:
        return "missing_label"
    return finding.title.lower()


def _normalize_selector(selector: str) -> str:
    return re.sub(r"\s+", " ", selector.strip().lower())


def _normalize_url(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(url)
    path = parsed.path.rstrip("/") or "/"
    return f"{parsed.scheme}://{parsed.netloc}{path}"


def _normalize_request_url(url: str) -> str:
    return _normalize_url(url.split("?", 1)[0])


# --------------------------------------------------------------------------- #
# Merge
# --------------------------------------------------------------------------- #
def _merge_group(group: List[Finding]) -> Finding:
    if len(group) == 1:
        primary = copy.deepcopy(group[0])
        _ensure_aggregation_fields(primary)
        return primary

    group_sorted = sorted(group, key=lambda f: (-f.severity.weight, f.id))
    primary = copy.deepcopy(group_sorted[0])
    _ensure_aggregation_fields(primary)

    pages: Set[str] = set()
    viewports: Set[str] = set()
    related: Set[str] = set()

    for item in group:
        if item.page_url:
            pages.add(item.page_url)
        if item.viewport:
            viewports.add(item.viewport)
        if item.id != primary.id:
            related.add(item.id)
        if item.screenshot and not primary.screenshot:
            primary.screenshot = item.screenshot

    primary.affected_pages = sorted(pages)
    primary.affected_viewports = sorted(viewports)
    primary.occurrences = len(group)
    primary.suppressed_duplicates = len(group) - 1
    primary.related_findings = sorted(set(primary.related_findings) | related)
    primary.is_primary = True

    _apply_merged_title_and_description(primary, group)
    return primary


def _ensure_aggregation_fields(finding: Finding) -> None:
    if finding.page_url and not finding.affected_pages:
        finding.affected_pages = [finding.page_url]
    if finding.viewport and not finding.affected_viewports:
        finding.affected_viewports = [finding.viewport]
    if finding.occurrences < 1:
        finding.occurrences = 1


def _apply_merged_title_and_description(primary: Finding, group: List[Finding]) -> None:
    n_pages = len(primary.affected_pages)
    n_viewports = len(primary.affected_viewports)
    n = primary.occurrences

    if primary.type == FindingType.CONSOLE and n_pages > 1:
        primary.title = "JavaScript console error"
        primary.description = (
            f"Same console error repeated across {n_pages} pages "
            f"({primary.suppressed_duplicates + 1} occurrences)."
        )
        return

    if primary.title in _GLOBAL_DOCUMENT_TITLES and n_pages > 1:
        primary.description = (
            f"{primary.description.rstrip('.')} "
            f"(observed on {n_pages} pages)."
        )
        return

    if (
        primary.type == FindingType.ACCESSIBILITY
        and _accessibility_issue_kind(primary) == "missing_label"
        and n > 1
    ):
        primary.title = "Missing label on form controls"
        primary.description = (
            f"Form inputs lack associated labels. "
            f"Occurrences: {n}. Pages affected: {n_pages}."
        )
        return

    if (
        primary.type == FindingType.ACCESSIBILITY
        and _accessibility_issue_kind(primary) == "missing_alt"
        and n > 1
    ):
        primary.title = "Images missing alt text"
        primary.description = (
            f"Images are missing alternative text for screen readers. "
            f"Occurrences: {n}. Pages affected: {n_pages}."
        )
        return

    if (
        primary.type == FindingType.ACCESSIBILITY
        and primary.selector
        and n_pages > 1
        and _accessibility_issue_kind(primary) == "missing_accessible_name"
    ):
        primary.title = _friendly_component_title(primary.selector)
        primary.description = (
            f"Interactive elements matching `{primary.selector}` lack accessible names "
            f"across {n_pages} pages ({n} occurrences)."
        )
        return

    if (
        primary.type == FindingType.ACCESSIBILITY
        and _accessibility_issue_kind(primary) == "missing_accessible_name"
        and n > 1
    ):
        primary.title = "Interactive elements missing accessible names"
        primary.description = (
            f"Buttons and links lack accessible names. "
            f"Occurrences: {n}. Pages affected: {n_pages}."
        )
        return

    if primary.title == "Horizontal overflow on page" and n_pages > 1:
        _apply_horizontal_overflow_merge(primary, group)
        return

    if primary.title == "Element extends beyond viewport" and n_pages > 1:
        _apply_element_overflow_merge(primary, group)
        return

    if primary.title == "Element extends beyond viewport" and n_viewports > 1:
        vp_label = ", ".join(primary.affected_viewports)
        primary.title = f"Responsive overflow in {primary.selector or 'element'}"
        primary.description = (
            f"Element extends beyond the viewport on multiple breakpoints "
            f"({vp_label}). {primary.description}"
        )
        primary.viewport = None
        return

    if primary.title == "Horizontal overflow on page" and n_viewports > 1:
        _apply_horizontal_overflow_merge(primary, group)
        primary.viewport = None
        return

    if n > 1 and n_pages > 1:
        primary.description = (
            f"{primary.description.rstrip('.')} "
            f"(repeated across {n_pages} pages, {n} occurrences)."
        )


def _friendly_component_title(selector: str) -> str:
    sel = selector.lower()
    if "social" in sel:
        return "Footer social links lack accessible names"
    if "footer" in sel:
        return "Footer controls lack accessible names"
    if "nav" in sel:
        return "Navigation controls lack accessible names"
    return f"Repeated accessibility issue ({selector})"


def _apply_horizontal_overflow_merge(primary: Finding, group: List[Finding]) -> None:
    """Cluster page-level horizontal overflow into one root-cause finding."""
    primary.title = "Horizontal overflow"
    page_details: List[str] = []
    max_overflow = 0
    for item in group:
        ev = item.evidence or {}
        vp_w = ev.get("viewport_width") or ev.get("viewportWidth") or 0
        scroll_w = ev.get("scroll_width") or ev.get("scrollWidth") or 0
        overflow_px = max(0, int(scroll_w) - int(vp_w)) if scroll_w and vp_w else 0
        max_overflow = max(max_overflow, overflow_px)
        page_label = item.page_url or "unknown"
        if overflow_px:
            page_details.append(f"{page_label} (+{overflow_px}px)")
        else:
            page_details.append(page_label)

    primary.description = (
        f"Horizontal overflow detected on {len(primary.affected_pages)} page(s). "
        f"Max overflow: {max_overflow}px."
    )
    primary.evidence = {
        **(primary.evidence or {}),
        "affected_page_details": page_details,
        "max_overflow_px": max_overflow,
        "root_cause_type": "horizontal_overflow",
    }
    primary.root_cause = primary.root_cause or (
        f"Content exceeds viewport width (up to +{max_overflow}px). "
        "Likely fixed-width element or missing max-width constraint."
    )
    primary.suggested_fix = primary.suggested_fix or (
        "Use max-width: 100% on wide containers and remove fixed pixel widths."
    )


def _apply_element_overflow_merge(primary: Finding, group: List[Finding]) -> None:
    """Cluster element overflow across pages by selector."""
    selector = primary.selector or "element"
    primary.title = f"Responsive overflow: {selector}"
    page_details: List[str] = []
    for item in group:
        ev = item.evidence or {}
        vp_w = ev.get("viewport_width") or ev.get("viewportWidth") or 0
        right = ev.get("right") or ev.get("width") or 0
        overflow_px = max(0, int(right) - int(vp_w)) if right and vp_w else 0
        page_label = item.page_url or "unknown"
        vp = item.viewport or ""
        suffix = f" (+{overflow_px}px)" if overflow_px else ""
        page_details.append(f"{page_label} [{vp}]{suffix}" if vp else f"{page_label}{suffix}")

    primary.description = (
        f"Element `{selector}` extends beyond the viewport on "
        f"{len(primary.affected_pages)} page(s)."
    )
    primary.evidence = {
        **(primary.evidence or {}),
        "affected_page_details": page_details,
        "root_cause_type": "element_overflow",
    }


_GENERIC_OVERFLOW_TAGS = frozenset({"span", "a", "li", "p", "h1", "h2", "h3", "h4", "button", "img", "label"})


def _suppress_descendant_overflow_findings(
    findings: List[Finding],
) -> Tuple[List[Finding], List[Finding]]:
    """Collapse child overflow symptoms into ancestor/root overflow findings."""
    overflow = [
        f
        for f in findings
        if f.title == "Element extends beyond viewport" or f.title.startswith("Responsive overflow in")
    ]
    if len(overflow) < 2:
        return findings, []

    groups: Dict[Tuple[str, str], List[Finding]] = defaultdict(list)
    for finding in overflow:
        groups[(_normalize_url(finding.page_url or ""), finding.viewport or "")].append(finding)

    suppressed_ids: Set[str] = set()
    suppressed: List[Finding] = []

    for group in groups.values():
        for child in group:
            if child.id in suppressed_ids:
                continue
            for parent in group:
                if parent.id == child.id or parent.id in suppressed_ids:
                    continue
                if not _overflow_child_of_parent(child.selector or "", parent.selector or ""):
                    continue
                if _overflow_selector_score(parent.selector or "") < _overflow_selector_score(child.selector or ""):
                    continue
                suppressed_ids.add(child.id)
                suppressed.append(child)
                if child.id not in parent.related_findings:
                    parent.related_findings.append(child.id)
                trace = get_trace()
                if trace:
                    trace.log_suppression(
                        original_finding_id=parent.id,
                        suppressed_finding_id=child.id,
                        suppression_reason="overflow_descendant",
                        parent_group_id=parent.id,
                        same_page=True,
                        same_bug_type=True,
                        same_selector=False,
                        original=parent,
                        suppressed=child,
                    )
                break

    if not suppressed_ids:
        return findings, []

    kept = [f for f in findings if f.id not in suppressed_ids]
    return kept, suppressed


def _overflow_selector_score(selector: str) -> int:
    if not selector:
        return 0
    score = 0
    if "#" in selector:
        score += 10
    if "." in selector:
        score += 5
    tag = selector.split("#", 1)[0].split(".", 1)[0]
    if tag not in _GENERIC_OVERFLOW_TAGS:
        score += 2
    return score


def _overflow_child_of_parent(child: str, parent: str) -> bool:
    child_norm = _normalize_selector(child)
    parent_norm = _normalize_selector(parent)
    if not child_norm or not parent_norm or child_norm == parent_norm:
        return False

    child_tag = child_norm.split("#", 1)[0].split(".", 1)[0]
    if child_tag in _GENERIC_OVERFLOW_TAGS and ("." in parent_norm or "#" in parent_norm):
        return True

    return _selector_implies_containment(parent_norm, child_norm)


# --------------------------------------------------------------------------- #
# Overlap false-positive filter (used by visual_analyzer)
# --------------------------------------------------------------------------- #
def is_false_positive_overlap(a: str, b: str, overlap: Dict[str, Any]) -> bool:
    """Return True when an overlap finding should be suppressed."""
    a_norm = _normalize_selector(a)
    b_norm = _normalize_selector(b)

    if a_norm in _GENERIC_SELECTORS or b_norm in _GENERIC_SELECTORS:
        return True

    if _selector_implies_containment(a_norm, b_norm):
        return True

    area = int(overlap.get("overlapX", 0)) * int(overlap.get("overlapY", 0))
    if area < _MIN_OVERLAP_AREA:
        return True

    return False


def _selector_implies_containment(outer: str, inner: str) -> bool:
    """Heuristic: parent layout containers vs child blocks."""
    if outer == inner:
        return True

    outer_parts = outer.split(".")
    inner_parts = inner.split(".")

    if len(outer_parts) == 1 and len(inner_parts) > 1:
        if outer_parts[0] in {"section", "article", "main", "header", "footer", "div"}:
            return True

    container_tags = {"section", "article", "main", "header", "footer", "div", "nav"}
    outer_tag = outer_parts[0].split("#", 1)[0]
    inner_tag = inner_parts[0].split("#", 1)[0]

    if outer_tag in container_tags and inner_tag in {"h1", "h2", "h3", "h4", "p", "span", "a", "button", "article"}:
        if outer_tag == inner_tag:
            return outer.startswith(inner) or inner.startswith(outer)
        return True

    if outer in inner or inner in outer:
        return True

    return False


# --------------------------------------------------------------------------- #
# Enterprise QC grouping
# --------------------------------------------------------------------------- #
def partition_visual_suggestions(findings: List[Finding]) -> tuple[List[Finding], List[Finding]]:
    """Separate subjective visual suggestions from objective findings."""
    objective: List[Finding] = []
    suggestions: List[Finding] = []
    for f in findings:
        if f.type == FindingType.VISUAL_SUGGESTION or f.title == "Excessive Vertical Gap":
            if f.type != FindingType.VISUAL_SUGGESTION:
                f.type = FindingType.VISUAL_SUGGESTION
            suggestions.append(f)
        elif f.title == "Overlapping content blocks":
            suggestions.append(f)
        else:
            objective.append(f)
    return objective, suggestions


def _rollup_broken_assets(findings: List[Finding], min_count: int = 4) -> List[Finding]:
    """Roll up many broken image findings into one grouped finding."""
    broken = [f for f in findings if f.title.startswith("Broken image")]
    if len(broken) < min_count:
        return findings

    others = [f for f in findings if f not in broken]
    pages = sorted({f.page_url for f in broken if f.page_url})
    urls: List[str] = []
    for f in broken:
        url = (f.evidence or {}).get("url", "")
        if url and url not in urls:
            urls.append(url)

    pattern = _common_path_pattern(urls)
    grouped = copy.deepcopy(broken[0])
    grouped.title = "Multiple broken image assets"
    grouped.description = (
        f"{sum(f.occurrences for f in broken)} broken image occurrences "
        f"across {len(pages)} page(s)."
    )
    grouped.recommendation = (
        "Fix asset paths or restore missing files. Check build output and CDN configuration."
    )
    grouped.severity = Severity.HIGH
    grouped.affected_pages = pages
    grouped.occurrences = sum(f.occurrences for f in broken)
    grouped.suppressed_duplicates = len(broken) - 1
    grouped.evidence = {
        "total_count": grouped.occurrences,
        "affected_pages": pages,
        "sample_urls": urls[:10],
        "common_pattern": pattern,
        "likely_cause": "Missing or incorrect asset path in build/deploy",
        "suggested_fix": "Verify public/ assets folder and base URL configuration",
    }
    grouped.qc_priority = "P0"
    return others + [grouped]


def _common_path_pattern(urls: List[str]) -> Optional[str]:
    if not urls:
        return None
    parts = [u.split("/") for u in urls]
    min_len = min(len(p) for p in parts)
    common: List[str] = []
    for i in range(min_len):
        segment = parts[0][i]
        if all(p[i] == segment for p in parts):
            common.append(segment)
        else:
            break
    return "/".join(common) if common else None
