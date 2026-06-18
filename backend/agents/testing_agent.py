"""Agent 3 - Testing Agent.

Consumes the :class:`~backend.models.PageCapture` objects produced by the
exploration agent and applies deterministic, rule-based checks to produce
findings across five categories:

* **Functional** - page loads, slow loads, missing titles.
* **Network** - 404/500 responses, failed requests, slow APIs, failed assets.
* **Accessibility** - axe-core violations (if available) or an offline DOM audit.
* **Layout / Responsive** - horizontal overflow, excessive vertical gaps,
  off-screen and overlapping elements (per viewport).
* **Console** - JS errors, React warnings and hydration errors.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from ..config import QC_CONFIG, THRESHOLDS, Thresholds
from ..logging_config import get_logger
from ..models import Finding, FindingType, PageCapture, Severity
from ..services import accessibility_analyzer, visual_analyzer
from ..services.console_filters import should_suppress_console_message
from ..services.network_filters import (
    is_analytics_or_tracking_url,
    should_report_failed_request,
    should_report_http_error,
)
from ..services.spatial_suppression import SpatialSuppressor
from ..services.url_filters import is_download_navigation_error, is_download_url

logger = get_logger(__name__)

_ASSET_TYPES = {"image", "stylesheet", "script", "font", "media"}
_SLOW_API_RESOURCE_TYPES = {"xhr", "fetch"}
_HYDRATION_MARKERS = ("hydrat", "did not match", "text content does not match")
_REACT_WARNING_MARKERS = ("warning:", "react", "each child", "unique \"key\"")


class TestingAgent:
    """Apply QA rules to captured pages."""

    def __init__(self, thresholds: Thresholds = THRESHOLDS) -> None:
        self._thresholds = thresholds

    def run(self, pages: List[PageCapture]) -> List[Finding]:
        findings: List[Finding] = []
        for page in pages:
            findings.extend(self.run_page(page))
        logger.info("Testing agent produced %d findings", len(findings))
        return findings

    def run_page(self, page: PageCapture) -> List[Finding]:
        if page.is_file_download:
            return []
        suppressor = SpatialSuppressor(
            QC_CONFIG.spatial_suppression_radius_px,
            QC_CONFIG.max_findings_per_type_per_page,
        )
        selector_bboxes = self._selector_bbox_index(page)
        findings: List[Finding] = []
        findings.extend(self._functional(page))
        findings.extend(self._network(page))
        findings.extend(self._accessibility(page))
        findings.extend(self._layout(page, suppressor))
        findings.extend(self._console_hydration_only(page))
        findings.extend(self._download_links(page))
        findings.extend(self._broken_assets(page, suppressor, selector_bboxes))
        findings.extend(self._interaction(page))
        return findings

    # ------------------------------------------------------------------ #
    def _functional(self, page: PageCapture) -> List[Finding]:
        findings: List[Finding] = []
        if page.error:
            if is_download_navigation_error(page.error) or is_download_url(page.url):
                logger.debug("Ignoring download navigation for %s", page.url)
                return findings
            findings.append(
                Finding(
                    type=FindingType.FUNCTIONAL,
                    severity=Severity.CRITICAL,
                    title="Page failed to load",
                    description=f"Navigation to the page failed: {page.error}",
                    recommendation="Ensure the route is reachable and renders without fatal errors.",
                    page_url=page.url,
                    screenshot=self._primary_screenshot(page),
                )
            )
            return findings

        if page.load_time_ms and page.load_time_ms > self._thresholds.slow_load_ms:
            findings.append(
                Finding(
                    type=FindingType.FUNCTIONAL,
                    severity=Severity.MEDIUM,
                    title="Slow page load",
                    description=f"Page took {page.load_time_ms:.0f}ms to load "
                    f"(threshold {self._thresholds.slow_load_ms}ms).",
                    recommendation="Profile and optimise rendering / bundle size.",
                    page_url=page.url,
                    evidence={"load_time_ms": page.load_time_ms},
                )
            )

        if page.status and page.status < 400 and not page.title:
            findings.append(
                Finding(
                    type=FindingType.FUNCTIONAL,
                    severity=Severity.LOW,
                    title="Missing page title",
                    description="The page returned content but has no <title>.",
                    recommendation="Add a descriptive document title for SEO and accessibility.",
                    page_url=page.url,
                )
            )
        return findings

    # ------------------------------------------------------------------ #
    def _download_links(self, page: PageCapture) -> List[Finding]:
        """HEAD-check file links discovered on HTML pages (PDF resume, etc.)."""
        findings: List[Finding] = []
        download_links = [u for u in page.links if is_download_url(u)]
        if not download_links:
            return findings
        try:
            import httpx  # type: ignore
        except Exception:  # pragma: no cover
            return findings

        with httpx.Client(follow_redirects=True, timeout=10.0) as client:
            for link in download_links[:5]:
                try:
                    resp = client.head(link)
                    status = resp.status_code
                    if status == 405:
                        resp = client.get(link, headers={"Range": "bytes=0-0"})
                        status = resp.status_code
                    if status >= 400:
                        findings.append(
                            Finding(
                                type=FindingType.NETWORK,
                                severity=Severity.MEDIUM,
                                title="Download link unreachable",
                                description=f"File link returned HTTP {status}: {link}",
                                recommendation="Verify the file exists and the href path is correct.",
                                page_url=page.url,
                                evidence={"url": link, "status": status},
                            )
                        )
                except Exception as exc:  # noqa: BLE001
                    findings.append(
                        Finding(
                            type=FindingType.NETWORK,
                            severity=Severity.MEDIUM,
                            title="Download link unreachable",
                            description=f"Could not reach file link {link}: {exc}",
                            recommendation="Verify the file URL is publicly accessible.",
                            page_url=page.url,
                            evidence={"url": link},
                        )
                    )
        return findings

    # ------------------------------------------------------------------ #
    def _network(self, page: PageCapture) -> List[Finding]:
        findings: List[Finding] = []

        if page.status and page.status >= 400 and page.discovered_via == "direct":
            severity = Severity.CRITICAL if page.status >= 500 else Severity.HIGH
            findings.append(
                Finding(
                    type=FindingType.NETWORK,
                    severity=severity,
                    title=f"Page returned HTTP {page.status}",
                    description=f"The page responded with status {page.status}.",
                    recommendation="Fix the failing route or its upstream dependency.",
                    page_url=page.url,
                    evidence={"status": page.status},
                )
            )

        seen: set = set()
        for req in page.network_requests:
            key = (req.url, req.status, req.failed)
            if key in seen:
                continue
            seen.add(key)

            if req.failed:
                if is_analytics_or_tracking_url(req.url):
                    continue
                if not should_report_failed_request(req.url, req.resource_type):
                    continue
                severity = Severity.HIGH if req.resource_type in _ASSET_TYPES else Severity.MEDIUM
                findings.append(
                    Finding(
                        type=FindingType.NETWORK,
                        severity=severity,
                        title="Failed network request"
                        if req.resource_type not in _ASSET_TYPES
                        else "Failed asset load",
                        description=f"{req.method} {req.url} failed: {req.error_text or 'unknown'}.",
                        recommendation="Investigate the failing request / missing asset.",
                        page_url=page.url,
                        evidence=req.to_dict(),
                    )
                )
                continue

            if req.status and req.status >= 400:
                if is_analytics_or_tracking_url(req.url):
                    continue
                if not should_report_http_error(req.url, req.status, req.resource_type):
                    continue
                severity = Severity.CRITICAL if req.status >= 500 else Severity.MEDIUM
                findings.append(
                    Finding(
                        type=FindingType.NETWORK,
                        severity=severity,
                        title=f"Request returned HTTP {req.status}",
                        description=f"{req.method} {req.url} -> {req.status}.",
                        recommendation="Fix the failing endpoint or remove the dead request.",
                        page_url=page.url,
                        evidence=req.to_dict(),
                    )
                )
            elif req.duration_ms and req.duration_ms > self._thresholds.slow_request_ms:
                if req.resource_type not in _SLOW_API_RESOURCE_TYPES:
                    continue
                findings.append(
                    Finding(
                        type=FindingType.NETWORK,
                        severity=Severity.MEDIUM,
                        title="Slow network request",
                        description=f"Request to {req.url} took {req.duration_ms:.0f}ms.",
                        recommendation="Optimise the endpoint (caching, indexing, pagination).",
                        page_url=page.url,
                        evidence=req.to_dict(),
                    )
                )
        return findings

    # ------------------------------------------------------------------ #
    def _accessibility(self, page: PageCapture) -> List[Finding]:
        if page.accessibility_violations:
            return accessibility_analyzer.map_axe_results(
                {"violations": page.accessibility_violations}, page.url
            )
        if page.html:
            return accessibility_analyzer.analyze_html(page.html, page.url)
        # Minimal signal when neither axe nor HTML is available.
        if page.images_missing_alt:
            return [
                Finding(
                    type=FindingType.ACCESSIBILITY,
                    severity=Severity.HIGH,
                    title="Images missing alt text",
                    description=f"{page.images_missing_alt} image(s) have no alt attribute.",
                    recommendation="Add alt text to all meaningful images.",
                    page_url=page.url,
                    evidence={"count": page.images_missing_alt},
                )
            ]
        return []

    # ------------------------------------------------------------------ #
    def _layout(self, page: PageCapture, suppressor: SpatialSuppressor) -> List[Finding]:
        findings: List[Finding] = []
        for vp in page.viewports:
            if not vp.layout_metrics:
                continue
            vp_findings = visual_analyzer.analyze_layout_metrics(
                vp.layout_metrics, page.url, vp.viewport, self._thresholds, suppressor=suppressor
            )
            for finding in vp_findings:
                finding.screenshot = vp.screenshot
            findings.extend(vp_findings)
        return findings

    # ------------------------------------------------------------------ #
    def _console_hydration_only(self, page: PageCapture) -> List[Finding]:
        """Hydration/React warnings only — errors handled by console_analyzer."""
        findings: List[Finding] = []
        for msg in page.console_messages:
            level = (msg.level or "").lower()
            text_lower = msg.text.lower()
            if should_suppress_console_message(msg.text, level):
                continue
            if any(marker in text_lower for marker in _HYDRATION_MARKERS):
                findings.append(
                    Finding(
                        type=FindingType.CONSOLE,
                        severity=Severity.HIGH,
                        title="Hydration error",
                        description=msg.text[:300],
                        recommendation="Ensure server and client render identical markup.",
                        page_url=page.url,
                        evidence={"location": msg.location},
                        qc_priority="P0",
                    )
                )
            elif level in ("warning", "warn") and any(m in text_lower for m in _REACT_WARNING_MARKERS):
                findings.append(
                    Finding(
                        type=FindingType.CONSOLE,
                        severity=Severity.LOW,
                        title="React/framework warning",
                        description=msg.text[:300],
                        recommendation="Address the framework warning to avoid future bugs.",
                        page_url=page.url,
                        evidence={"location": msg.location},
                        qc_priority="P0",
                    )
                )
        return findings

    def _console(self, page: PageCapture) -> List[Finding]:
        findings: List[Finding] = []
        for msg in page.console_messages:
            level = (msg.level or "").lower()
            text_lower = msg.text.lower()

            if should_suppress_console_message(msg.text, level):
                continue

            if any(marker in text_lower for marker in _HYDRATION_MARKERS):
                findings.append(
                    Finding(
                        type=FindingType.CONSOLE,
                        severity=Severity.HIGH,
                        title="Hydration error",
                        description=msg.text[:300],
                        recommendation="Ensure server and client render identical markup.",
                        page_url=page.url,
                        evidence={"location": msg.location},
                    )
                )
            elif level == "error":
                findings.append(
                    Finding(
                        type=FindingType.CONSOLE,
                        severity=Severity.HIGH,
                        title="JavaScript console error",
                        description=msg.text[:300],
                        recommendation="Resolve the runtime error surfaced in the console.",
                        page_url=page.url,
                        evidence={"location": msg.location},
                    )
                )
            elif level in ("warning", "warn") and any(m in text_lower for m in _REACT_WARNING_MARKERS):
                findings.append(
                    Finding(
                        type=FindingType.CONSOLE,
                        severity=Severity.LOW,
                        title="React/framework warning",
                        description=msg.text[:300],
                        recommendation="Address the framework warning to avoid future bugs.",
                        page_url=page.url,
                        evidence={"location": msg.location},
                    )
                )
        return findings

    # ------------------------------------------------------------------ #
    def _broken_assets(
        self,
        page: PageCapture,
        suppressor: SpatialSuppressor,
        selector_bboxes: Dict[str, Dict],
    ) -> List[Finding]:
        findings: List[Finding] = []
        for asset in page.broken_assets:
            if not asset.get("verified_broken"):
                continue
            bbox = asset.get("bbox") or selector_bboxes.get(asset.get("selector", ""))
            if not suppressor.admit("broken_images", bbox):
                continue
            url = asset.get("url", "")
            findings.append(
                Finding(
                    type=FindingType.NETWORK,
                    severity=Severity.HIGH,
                    title="Broken image asset",
                    description=f"Image failed to load and did not render: {url}.",
                    recommendation="Fix the asset path or restore the missing file.",
                    page_url=page.url,
                    selector=asset.get("selector"),
                    confidence_level="certain",
                    evidence={**asset, "bounding_box": bbox, "verified_broken": True} if bbox else {**asset, "verified_broken": True},
                )
            )
        return findings

    def _deeplink(self, page: PageCapture) -> List[Finding]:
        """Developer appendix only — not a user-facing production defect."""
        if page.deeplink_supported is not False:
            return []
        return [
            Finding(
                type=FindingType.FUNCTIONAL,
                severity=Severity.INFO,
                title="Direct URL refresh/deep-linking not supported",
                description=(
                    f"The page at {page.url} renders when reached through UI navigation, "
                    "but a direct visit or browser refresh returns an error."
                ),
                recommendation="Add SPA fallback routing if deep-linking is required.",
                page_url=page.url,
                evidence={"discovered_via": page.discovered_via, "deeplink_supported": False, "developer_appendix": True},
            )
        ]

    def _interaction(self, page: PageCapture) -> List[Finding]:
        findings: List[Finding] = []
        for issue in page.interaction_issues:
            verdict = issue.get("verdict", "dead")
            if verdict in ("functional", "uncertain"):
                continue

            label = issue.get("text") or issue.get("selector") or "control"
            signals = issue.get("change_signals") or []

            findings.append(
                Finding(
                    type=FindingType.FUNCTIONAL,
                    severity=Severity.HIGH,
                    title="Non-functional interactive element",
                    description=(
                        f"Control '{label}' appears clickable but produced no URL, network, DOM, "
                        f"ARIA, class, or visual change after click."
                    ),
                    recommendation="Wire up a click handler, navigation target, or remove misleading affordance.",
                    page_url=page.url,
                    selector=issue.get("selector"),
                    confidence_level="certain",
                    evidence={
                        **issue,
                        "before_after_summary": {
                            "signals_checked": signals,
                            "before": issue.get("before_state"),
                            "after": issue.get("after_state"),
                        },
                    },
                )
            )
        return findings

    # ------------------------------------------------------------------ #
    @staticmethod
    def _primary_screenshot(page: PageCapture) -> Optional[str]:
        for vp in page.viewports:
            if vp.screenshot:
                return vp.screenshot
        return None

    @staticmethod
    def _selector_bbox_index(page: PageCapture) -> Dict[str, Dict]:
        index: Dict[str, Dict] = {}
        for vp in page.viewports:
            boxes = (vp.layout_metrics or {}).get("elementBoxes") or {}
            if not isinstance(boxes, dict):
                continue
            for selector, box in boxes.items():
                if selector and isinstance(box, dict) and selector not in index:
                    index[selector] = box
        return index
