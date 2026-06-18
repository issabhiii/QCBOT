"""Structured trace logging for finding creation, suppression, and evidence mapping."""

from __future__ import annotations

import contextvars
import json
import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from ..config import QC_CONFIG, REPORTS_DIR
from ..logging_config import get_logger
from ..models import Finding

logger = get_logger("qa_agent.trace")

_active: contextvars.ContextVar[Optional["FindingTraceCollector"]] = contextvars.ContextVar(
    "finding_trace", default=None
)


def get_trace() -> Optional["FindingTraceCollector"]:
    return _active.get()


def start_trace(report_id: str, target: str) -> "FindingTraceCollector":
    collector = FindingTraceCollector(
        report_id=report_id,
        target=target,
        verbose=QC_CONFIG.debug_findings,
    )
    _active.set(collector)
    return collector


def stop_trace() -> None:
    _active.set(None)


class FindingTraceCollector:
    """Per-scan collector for finding lifecycle debug artifacts."""

    def __init__(self, report_id: str, target: str, *, verbose: bool) -> None:
        self.report_id = report_id
        self.target = target
        self.verbose = verbose
        self.pages: List[Dict[str, Any]] = []
        self.raw_observations: List[Dict[str, Any]] = []
        self.suppressed_findings: List[Dict[str, Any]] = []
        self.normalized_findings: List[Dict[str, Any]] = []
        self.report_display_findings: List[Dict[str, Any]] = []
        self.evidence_mappings: List[Dict[str, Any]] = []
        self.warnings: List[str] = []
        self._logged_ids: Set[str] = set()

    def set_pages(self, pages: List[Any]) -> None:
        self.pages = [
            {
                "url": getattr(p, "url", None),
                "status": getattr(p, "status", None),
                "viewports": [vp.viewport for vp in getattr(p, "viewports", []) or []],
            }
            for p in pages
        ]

    def log_raw_observation(
        self,
        finding: Finding,
        *,
        detector: str,
        reason: str,
        raw_observation_id: Optional[str] = None,
    ) -> None:
        if finding.id in self._logged_ids:
            return
        self._logged_ids.add(finding.id)
        entry = _finding_trace_entry(finding, detector=detector, reason=reason, verbose=self.verbose)
        entry["raw_observation_id"] = raw_observation_id or finding.id
        self.raw_observations.append(entry)
        logger.debug(
            "FINDING_CREATED id=%s detector=%s category=%s title=%r page=%s selector=%s",
            finding.id,
            detector,
            finding.type.value,
            finding.title,
            finding.page_url,
            finding.selector,
        )

    def log_suppression(
        self,
        *,
        original_finding_id: str,
        suppressed_finding_id: str,
        suppression_reason: str,
        parent_group_id: Optional[str] = None,
        same_selector: Optional[bool] = None,
        same_bug_type: Optional[bool] = None,
        same_page: Optional[bool] = None,
        distance_px: Optional[float] = None,
        spatial_region: Optional[Dict[str, Any]] = None,
        original: Optional[Finding] = None,
        suppressed: Optional[Finding] = None,
    ) -> None:
        entry: Dict[str, Any] = {
            "original_finding_id": original_finding_id,
            "suppressed_finding_id": suppressed_finding_id,
            "suppression_reason": suppression_reason,
            "parent_group_id": parent_group_id,
            "same_selector": same_selector,
            "same_bug_type": same_bug_type,
            "same_page": same_page,
            "distance_px": distance_px,
            "spatial_suppression_region": spatial_region,
        }
        if self.verbose and original is not None:
            entry["original"] = _finding_trace_entry(original)
        if self.verbose and suppressed is not None:
            entry["suppressed"] = _finding_trace_entry(suppressed)
        self.suppressed_findings.append(entry)
        logger.debug(
            "FINDING_SUPPRESSED original=%s suppressed=%s reason=%s parent=%s",
            original_finding_id,
            suppressed_finding_id,
            suppression_reason,
            parent_group_id,
        )

    def log_normalized(self, findings: List[Finding]) -> None:
        self.normalized_findings = [
            {
                "finding_id": f.id,
                "title": f.title,
                "type": f.type.value,
                "severity": f.severity.value,
                "occurrences": f.occurrences,
                "suppressed_duplicates": f.suppressed_duplicates,
                "related_findings": list(f.related_findings),
                "page_url": f.page_url,
                "selector": f.selector,
            }
            for f in findings
        ]

    def log_evidence_mapping(
        self,
        finding: Finding,
        *,
        screenshot_path: Optional[str],
        crop_path: Optional[str],
        bbox: Optional[Dict[str, Any]],
        raw_in_group: int,
        suppressed_in_group: int,
        selection_reason: str,
    ) -> None:
        entry = {
            "issue_id": finding.id,
            "representative_finding_id": finding.id,
            "selected_screenshot": screenshot_path,
            "selected_crop": crop_path,
            "selected_bbox": bbox,
            "raw_observations_in_group": raw_in_group,
            "suppressed_in_group": suppressed_in_group,
            "selection_reason": selection_reason,
            "page_url": finding.page_url,
            "viewport": finding.viewport,
            "selector": finding.selector,
        }
        self.evidence_mappings.append(entry)
        logger.debug(
            "EVIDENCE_MAPPED id=%s screenshot=%s crop=%s reason=%s",
            finding.id,
            screenshot_path,
            crop_path,
            selection_reason,
        )

    def log_display_findings(self, findings: List[Finding]) -> None:
        self.report_display_findings = [
            {
                "finding_id": f.id,
                "title": f.title,
                "severity": f.severity.value,
                "type": f.type.value,
                "page_url": f.page_url,
                "selector": f.selector,
                "has_bbox": bool((f.evidence or {}).get("bounding_box")),
                "screenshot": (f.evidence or {}).get("annotated_screenshot_path") or f.screenshot,
            }
            for f in findings
        ]

    def run_sanity_checks(self, findings: List[Finding]) -> None:
        for finding in findings:
            ev = finding.evidence or {}
            bbox = ev.get("bounding_box")
            has_visible_bbox = _has_visible_bbox(bbox)
            screenshot = ev.get("annotated_screenshot_path") or ev.get("screenshot_path") or finding.screenshot
            visibility = ev.get("visibility_state", "unknown")

            if screenshot and not has_visible_bbox and visibility not in ("hidden", "inactive"):
                if not ev.get("dom_only") and not ev.get("skip_screenshot"):
                    msg = (
                        f"EVIDENCE_MISMATCH: finding {finding.id} ({finding.title!r}) "
                        "has no visible bbox but full-page screenshot was attached."
                    )
                    self.warnings.append(msg)
                    logger.warning(msg)

            shot_url = ev.get("screenshot_page_url") or ev.get("page_url")
            if screenshot and finding.page_url and shot_url:
                if _normalize_url(finding.page_url) != _normalize_url(shot_url):
                    msg = (
                        f"EVIDENCE_URL_MISMATCH: finding {finding.id} page={finding.page_url!r} "
                        f"screenshot_page={shot_url!r}"
                    )
                    self.warnings.append(msg)
                    logger.warning(msg)

            shot_viewport = ev.get("screenshot_viewport") or ev.get("viewport")
            if finding.viewport and shot_viewport and finding.viewport != shot_viewport:
                msg = (
                    f"EVIDENCE_VIEWPORT_MISMATCH: finding {finding.id} "
                    f"viewport={finding.viewport!r} screenshot_viewport={shot_viewport!r}"
                )
                self.warnings.append(msg)
                logger.warning(msg)

            if finding.related_findings and len(finding.related_findings) > 1:
                selectors = {finding.selector}
                pages = {finding.page_url}
                if finding.selector:
                    selectors.add(finding.selector)
                if len(selectors) > 1 or (
                    finding.affected_pages and len(set(finding.affected_pages)) > 1
                ):
                    mixed_pages = finding.affected_pages and len(set(finding.affected_pages)) > 1
                    if mixed_pages:
                        msg = (
                            f"GROUPING_MIXED_SELECTORS: finding {finding.id} grouped items "
                            f"across pages {finding.affected_pages!r}"
                        )
                        self.warnings.append(msg)
                        logger.warning(msg)

    def save(self) -> str:
        payload: Dict[str, Any] = {
            "report_id": self.report_id,
            "target": self.target,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "verbose": self.verbose,
            "pages": self.pages,
            "counts": {
                "raw_observations": len(self.raw_observations),
                "suppressed": len(self.suppressed_findings),
                "normalized": len(self.normalized_findings),
                "displayed": len(self.report_display_findings),
                "warnings": len(self.warnings),
            },
            "warnings": self.warnings,
            "normalized_findings": self.normalized_findings,
            "suppressed_findings": self.suppressed_findings,
            "evidence_mappings": self.evidence_mappings,
            "report_display_findings": self.report_display_findings,
        }
        if self.verbose:
            payload["raw_observations"] = self.raw_observations
        else:
            payload["raw_observations"] = [
                {
                    "finding_id": r["finding_id"],
                    "detector": r.get("detector"),
                    "category": r.get("category"),
                    "title": r.get("title"),
                    "page_url": r.get("page_url"),
                    "selector": r.get("selector"),
                    "reason": r.get("reason"),
                }
                for r in self.raw_observations
            ]

        path = REPORTS_DIR / f"{self.report_id}_debug_trace.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        logger.info("Debug trace saved: %s", path)
        return str(path)


def _finding_trace_entry(
    finding: Finding,
    *,
    detector: str = "",
    reason: str = "",
    verbose: bool = False,
) -> Dict[str, Any]:
    ev = finding.evidence or {}
    dom = ev.get("dom_context") or {}
    bbox = ev.get("bounding_box")
    outer = ev.get("outer_html") or ev.get("html") or ""
    if len(outer) > 500:
        outer = outer[:500] + "…"

    entry: Dict[str, Any] = {
        "finding_id": finding.id,
        "detector": detector or ev.get("detector", ""),
        "category": finding.type.value,
        "title": finding.title,
        "severity": finding.severity.value,
        "page_url": finding.page_url,
        "viewport": finding.viewport,
        "selector": finding.selector,
        "tag_name": ev.get("tag_name") or dom.get("tag"),
        "element_text": ev.get("element_text") or dom.get("text_snippet"),
        "placeholder": ev.get("placeholder"),
        "aria_label": ev.get("aria_label"),
        "name": ev.get("name"),
        "bounding_box": bbox,
        "visibility_state": ev.get("visibility_state", "unknown"),
        "screenshot_path": ev.get("screenshot_path") or finding.screenshot,
        "crop_path": ev.get("crop_path"),
        "reason": reason or ev.get("creation_reason", ""),
    }
    if verbose or QC_CONFIG.debug_findings:
        entry["outer_html_snippet"] = outer
    return entry


def _has_visible_bbox(bbox: Optional[Dict[str, Any]]) -> bool:
    if not bbox:
        return False
    w = float(bbox.get("width", 0) or 0)
    h = float(bbox.get("height", 0) or 0)
    return w > 2 and h > 2


def _normalize_url(url: str) -> str:
    return (url or "").rstrip("/").split("?", 1)[0]


def bbox_center_distance(a: Optional[Dict[str, Any]], b: Optional[Dict[str, Any]]) -> Optional[float]:
    if not a or not b:
        return None
    ax = float(a.get("x", 0)) + float(a.get("width", 0)) / 2
    ay = float(a.get("y", 0)) + float(a.get("height", 0)) / 2
    bx = float(b.get("x", 0)) + float(b.get("width", 0)) / 2
    by = float(b.get("y", 0)) + float(b.get("height", 0)) / 2
    return math.hypot(ax - bx, ay - by)
