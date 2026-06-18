"""Domain models for the QA Agent platform.

Two layers of models are defined:

* **Internal dataclasses** - rich, mutable structures passed between agents and
  services. They are pure-Python and trivially unit-testable.
* **API schemas** - Pydantic models used only at the FastAPI boundary.

Keeping the two layers separate means the internal pipeline never depends on
the web framework, and an AI layer can later consume the same dataclasses.
"""

from __future__ import annotations

import enum
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator

from .config import QC_CONFIG


# --------------------------------------------------------------------------- #
# Enums
# --------------------------------------------------------------------------- #
class Severity(str, enum.Enum):
    """Issue severity levels, ordered from least to most severe."""

    INFO = "INFO"
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"

    @property
    def weight(self) -> int:
        return _SEVERITY_WEIGHTS[self]


_SEVERITY_WEIGHTS: Dict[Severity, int] = {
    Severity.INFO: 0,
    Severity.LOW: 1,
    Severity.MEDIUM: 2,
    Severity.HIGH: 3,
    Severity.CRITICAL: 4,
}


class ReleaseBucket(str, enum.Enum):
    """Release-readiness bucket — mutually exclusive executive categories."""

    PRODUCTION_DEFECT = "production_defect"
    BUSINESS_RISK = "business_risk"
    ACCESSIBILITY = "accessibility"
    COMPLIANCE = "compliance"


class FindingType(str, enum.Enum):
    """High-level category of a finding."""

    FUNCTIONAL = "functional"
    NETWORK = "network"
    ACCESSIBILITY = "accessibility"
    LAYOUT = "layout"
    RESPONSIVE = "responsive"
    CONSOLE = "console"
    STATIC_CODE = "static_code"
    VISUAL_SUGGESTION = "visual_suggestion"
    CONTENT = "content"
    SECURITY = "security"
    LIGHTHOUSE = "lighthouse"
    JOURNEY = "journey"


class QCPriority(str, enum.Enum):
    """Enterprise QC priority tier."""

    P0 = "P0"  # Objective failures
    P1 = "P1"  # Compatibility & journeys
    P2 = "P2"  # Security & content


class RunMode(str, enum.Enum):
    """How a test run was initiated."""

    URL = "url"
    GITHUB = "github"


class RunStatus(str, enum.Enum):
    """Lifecycle status of a test run."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


# --------------------------------------------------------------------------- #
# Findings
# --------------------------------------------------------------------------- #
@dataclass
class Finding:
    """A single QA issue detected by any agent."""

    type: FindingType
    severity: Severity
    title: str
    description: str
    recommendation: str = ""
    # Web context
    page_url: Optional[str] = None
    viewport: Optional[str] = None
    selector: Optional[str] = None
    screenshot: Optional[str] = None
    # Source context (GitHub mode / static analysis)
    file: Optional[str] = None
    line: Optional[int] = None
    # Source attribution (GitHub mode enrichment)
    likely_file: Optional[str] = None
    likely_line: Optional[int] = None
    likely_component: Optional[str] = None
    attribution_confidence: Optional[float] = None
    matched_on: List[str] = field(default_factory=list)
    root_cause: Optional[str] = None
    suggested_fix: Optional[str] = None
    before_after_example: Optional[str] = None
    # Free-form evidence (rule ids, measured values, raw payloads, ...)
    evidence: Dict[str, Any] = field(default_factory=dict)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    # Deduplication / aggregation (populated by finding_normalizer)
    affected_pages: List[str] = field(default_factory=list)
    affected_viewports: List[str] = field(default_factory=list)
    occurrences: int = 1
    suppressed_duplicates: int = 0
    is_primary: bool = True
    related_findings: List[str] = field(default_factory=list)
    # Phase 2 — optional AI annotation (populated by ai_verifier)
    ai_verdict: Optional[str] = None
    ai_confidence: Optional[float] = None
    ai_reason: Optional[str] = None
    ai_status: Optional[str] = None  # reviewed | skipped | failed
    improved_fix: Optional[str] = None
    # Enterprise QC
    qc_priority: Optional[str] = None  # P0 | P1 | P2
    failure_recording: Dict[str, Any] = field(default_factory=dict)
    confidence_level: Optional[str] = None  # certain | likely | needs_review
    release_bucket: Optional[str] = None  # production_defect | business_risk | accessibility | compliance
    impact_summary: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["type"] = self.type.value
        data["severity"] = self.severity.value
        if self.attribution_confidence is not None:
            data["attribution_confidence"] = round(self.attribution_confidence, 2)
        if self.matched_on:
            data["attribution"] = {
                "file": self.likely_file,
                "line": self.likely_line,
                "component": self.likely_component,
                "confidence": round(self.attribution_confidence or 0, 2),
                "matched_on": self.matched_on,
            }
        # Surface bbox and AI fields at top level for the workspace UI
        bbox = (self.evidence or {}).get("bounding_box")
        if bbox:
            data["bounding_box"] = bbox
        if self.evidence.get("source_snippet"):
            data["source_snippet"] = self.evidence["source_snippet"]
        if self.ai_verdict or self.evidence.get("ai_verdict"):
            data["ai_verdict"] = self.ai_verdict or self.evidence.get("ai_verdict")
            data["ai_confidence"] = self.ai_confidence or self.evidence.get("ai_confidence")
            data["ai_reason"] = self.ai_reason or self.evidence.get("ai_reason")
            data["ai_status"] = self.ai_status or self.evidence.get("ai_status")
            if self.improved_fix or self.evidence.get("improved_fix"):
                data["improved_fix"] = self.improved_fix or self.evidence.get("improved_fix")
        if self.qc_priority:
            data["qc_priority"] = self.qc_priority
        if self.confidence_level:
            data["confidence_level"] = self.confidence_level
        if self.release_bucket:
            data["release_bucket"] = self.release_bucket
        if self.impact_summary:
            data["impact_summary"] = self.impact_summary
        if self.failure_recording:
            data["failure_recording"] = self.failure_recording
        # Promote evidence pack fields for workspace / reports
        ev = self.evidence or {}
        for key in (
            "screenshot_path",
            "annotated_screenshot_path",
            "browser",
            "device",
            "reproduction_steps",
            "console_context",
            "network_context",
            "timestamp",
        ):
            if ev.get(key) is not None:
                data[key] = ev[key]
        return data


# --------------------------------------------------------------------------- #
# Web exploration artefacts
# --------------------------------------------------------------------------- #
@dataclass
class NetworkRequest:
    """A network request captured during exploration."""

    url: str
    method: str = "GET"
    status: Optional[int] = None
    resource_type: Optional[str] = None
    duration_ms: Optional[float] = None
    failed: bool = False
    error_text: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ConsoleMessage:
    """A browser console message captured during exploration."""

    level: str
    text: str
    location: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ViewportCapture:
    """Per-viewport capture of a single page."""

    viewport: str
    width: int
    height: int
    screenshot: Optional[str] = None
    scroll_width: Optional[int] = None
    scroll_height: Optional[int] = None
    layout_metrics: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class PageCapture:
    """Everything captured for a single page across all viewports."""

    url: str
    title: str = ""
    status: Optional[int] = None
    load_time_ms: Optional[float] = None
    links: List[str] = field(default_factory=list)
    buttons: int = 0
    forms: int = 0
    images_missing_alt: int = 0
    network_requests: List[NetworkRequest] = field(default_factory=list)
    console_messages: List[ConsoleMessage] = field(default_factory=list)
    accessibility_violations: List[Dict[str, Any]] = field(default_factory=list)
    viewports: List[ViewportCapture] = field(default_factory=list)
    error: Optional[str] = None
    # True when this capture is a file download (PDF, etc.), not an HTML page.
    is_file_download: bool = False
    broken_assets: List[Dict[str, Any]] = field(default_factory=list)
    interaction_issues: List[Dict[str, Any]] = field(default_factory=list)
    # How this page was reached during exploration.
    discovered_via: str = "direct"  # seed | click | direct
    navigation_selector: Optional[str] = None
    deeplink_supported: Optional[bool] = None
    # Raw HTML retained in-memory for offline analysis; never serialised.
    html: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "url": self.url,
            "title": self.title,
            "status": self.status,
            "load_time_ms": self.load_time_ms,
            "links": self.links,
            "buttons": self.buttons,
            "forms": self.forms,
            "images_missing_alt": self.images_missing_alt,
            "network_requests": [r.to_dict() for r in self.network_requests],
            "console_messages": [c.to_dict() for c in self.console_messages],
            "accessibility_violations": self.accessibility_violations,
            "viewports": [v.to_dict() for v in self.viewports],
            "error": self.error,
            "discovered_via": self.discovered_via,
            "navigation_selector": self.navigation_selector,
            "deeplink_supported": self.deeplink_supported,
        }


# --------------------------------------------------------------------------- #
# Repository analysis artefacts
# --------------------------------------------------------------------------- #
@dataclass
class RepoForm:
    """A form discovered in source code."""

    name: str
    file: str
    line: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class RepoAnalysis:
    """Structured understanding of a repository."""

    framework: str = "Unknown"
    languages: List[str] = field(default_factory=list)
    pages: List[str] = field(default_factory=list)
    routes: List[str] = field(default_factory=list)
    components: List[str] = field(default_factory=list)
    apis: List[str] = field(default_factory=list)
    forms: List[RepoForm] = field(default_factory=list)
    local_path: Optional[str] = None
    repo_url: Optional[str] = None
    package_managers: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["forms"] = [f.to_dict() for f in self.forms]
        return data


# --------------------------------------------------------------------------- #
# Aggregate report
# --------------------------------------------------------------------------- #
@dataclass
class Report:
    """The aggregate result of a test run."""

    report_id: str
    mode: RunMode
    target: str
    status: RunStatus = RunStatus.PENDING
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    completed_at: Optional[str] = None
    findings: List[Finding] = field(default_factory=list)
    pages: List[PageCapture] = field(default_factory=list)
    repo_analysis: Optional[RepoAnalysis] = None
    error: Optional[str] = None
    html_path: Optional[str] = None
    json_path: Optional[str] = None
    raw_observation_count: int = 0
    suppressed_duplicate_count: int = 0
    normalized_finding_count: int = 0
    displayed_finding_count: int = 0
    hidden_finding_count: int = 0
    low_confidence_finding_count: int = 0
    # Phase 2 workspace fields
    events: List[Dict[str, Any]] = field(default_factory=list)
    progress: Dict[str, str] = field(default_factory=dict)
    source_cache: Dict[str, str] = field(default_factory=dict)
    ai_review: Dict[str, Any] = field(default_factory=dict)
    deployment_discovery: Dict[str, Any] = field(default_factory=dict)
    # Enterprise QC sections (structured, not one endless findings list)
    visual_suggestions: List[Dict[str, Any]] = field(default_factory=list)
    console_logs: List[Dict[str, Any]] = field(default_factory=list)
    journey_results: List[Dict[str, Any]] = field(default_factory=list)
    lighthouse_results: List[Dict[str, Any]] = field(default_factory=list)
    browser_matrix: List[Dict[str, Any]] = field(default_factory=list)
    device_matrix: List[Dict[str, Any]] = field(default_factory=list)
    accessibility_summary: Dict[str, Any] = field(default_factory=dict)
    security_summary: Dict[str, Any] = field(default_factory=dict)
    content_summary: Dict[str, Any] = field(default_factory=dict)
    content_suggestions: List[Dict[str, Any]] = field(default_factory=list)
    qc_sections: Dict[str, Any] = field(default_factory=dict)
    diagnostic_findings: List[Dict[str, Any]] = field(default_factory=list)
    raw_observation_findings: List[Dict[str, Any]] = field(default_factory=list)
    content_findings: List[Dict[str, Any]] = field(default_factory=list)
    special_tests: List[str] = field(default_factory=list)
    custom_instructions: str = ""
    viewport_mode: str = "desktop"
    headed: Optional[bool] = None
    journey_evidence: Dict[str, Any] = field(default_factory=dict)
    pr_metadata: Dict[str, Any] = field(default_factory=dict)

    # ----- derived metrics ------------------------------------------------- #
    def severity_breakdown(self) -> Dict[str, int]:
        counts = {s.value: 0 for s in Severity}
        for finding in self.findings:
            counts[finding.severity.value] += 1
        return counts

    def type_breakdown(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for finding in self.findings:
            counts[finding.type.value] = counts.get(finding.type.value, 0) + 1
        return counts

    def sorted_findings(self) -> List[Finding]:
        return sorted(
            self.findings,
            key=lambda f: (-f.severity.weight, f.type.value, f.title),
        )

    def summary(self) -> Dict[str, Any]:
        breakdown = self.severity_breakdown()
        raw = self.raw_observation_count or len(self.findings)
        summary = {
            "raw_observations": raw,
            "total_findings": len(self.findings),
            "objective_issues": len(self.findings),
            "normalized_finding_count": self.normalized_finding_count or len(self.findings),
            "suppressed_duplicates": self.suppressed_duplicate_count,
            "displayed_findings": self.displayed_finding_count or len(self.findings),
            "hidden_findings": self.hidden_finding_count,
            "low_confidence_findings": self.low_confidence_finding_count,
            "pages_tested": len(self.pages),
            "severity_breakdown": breakdown,
            "type_breakdown": self.type_breakdown(),
            "critical": breakdown[Severity.CRITICAL.value],
            "high": breakdown[Severity.HIGH.value],
            "medium": breakdown[Severity.MEDIUM.value],
            "low": breakdown[Severity.LOW.value],
        }
        if self.ai_review:
            summary["ai_review"] = self.ai_review
        if self.deployment_discovery:
            summary["deployment_discovery"] = self.deployment_discovery
        if self.qc_sections:
            summary["qc_sections"] = self.qc_sections
        return summary

    def to_dict(self) -> Dict[str, Any]:
        return {
            "report_id": self.report_id,
            "mode": self.mode.value,
            "target": self.target,
            "status": self.status.value,
            "created_at": self.created_at,
            "completed_at": self.completed_at,
            "summary": self.summary(),
            "findings": [f.to_dict() for f in self.sorted_findings()],
            "pages": [p.to_dict() for p in self.pages],
            "repo_analysis": self.repo_analysis.to_dict() if self.repo_analysis else None,
            "error": self.error,
            "html_path": self.html_path,
            "json_path": self.json_path,
            "raw_observation_count": self.raw_observation_count,
            "suppressed_duplicate_count": self.suppressed_duplicate_count,
            "normalized_finding_count": self.normalized_finding_count or len(self.findings),
            "displayed_finding_count": self.displayed_finding_count or len(self.findings),
            "hidden_finding_count": self.hidden_finding_count,
            "low_confidence_finding_count": self.low_confidence_finding_count,
            "events": self.events,
            "progress": self.progress,
            "source_cache": self.source_cache,
            "ai_review": self.ai_review,
            "deployment_discovery": self.deployment_discovery,
            "visual_suggestions": self.visual_suggestions,
            "console_logs": self.console_logs,
            "journey_results": self.journey_results,
            "lighthouse_results": self.lighthouse_results,
            "browser_matrix": self.browser_matrix,
            "device_matrix": self.device_matrix,
            "accessibility_summary": self.accessibility_summary,
            "security_summary": self.security_summary,
            "content_summary": self.content_summary,
            "content_suggestions": self.content_suggestions,
            "qc_sections": self.qc_sections,
            "special_tests": self.special_tests,
            "custom_instructions": self.custom_instructions,
            "viewport_mode": self.viewport_mode,
            "headed": self.headed,
            "journey_evidence": self.journey_evidence,
            "pr_metadata": self.pr_metadata,
            "diagnostic_findings": self.diagnostic_findings,
            "raw_observation_findings": self.raw_observation_findings,
            "content_findings": self.content_findings,
            "report_mode": QC_CONFIG.report_mode,
        }


def new_report_id() -> str:
    """Generate a short, URL-safe report identifier."""
    return uuid.uuid4().hex[:16]


# --------------------------------------------------------------------------- #
# API schemas (Pydantic)
# --------------------------------------------------------------------------- #
class TestUrlRequest(BaseModel):
    """Request body for ``POST /test-url``."""

    url: str = Field(..., examples=["https://example.com"])

    @field_validator("url")
    @classmethod
    def _validate_url(cls, value: str) -> str:
        value = value.strip()
        if not value.startswith(("http://", "https://")):
            raise ValueError("url must start with http:// or https://")
        return value


class TestGithubRequest(BaseModel):
    """Request body for ``POST /test-github``."""

    repo_url: str = Field(..., examples=["https://github.com/company/project"])

    @field_validator("repo_url")
    @classmethod
    def _validate_repo(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("repo_url is required")
        return value


class TestRunResponse(BaseModel):
    """Response returned immediately after a run is accepted/completed."""

    report_id: str
    status: str
    mode: str
    target: str
    summary: Optional[Dict[str, Any]] = None
    html_url: Optional[str] = None
    json_url: Optional[str] = None


class ScanRequest(BaseModel):
    """Request body for ``POST /scan`` (Phase 2 interactive workspace)."""

    mode: str = Field(..., examples=["url"])
    target: str = Field(..., examples=["http://127.0.0.1:5173/"])
    special_tests: List[str] = Field(
        default_factory=list,
        examples=[["swipe selector=.carousel direction=left", "click text=Learn More"]],
    )
    custom_instructions: str = Field(
        default="",
        description="Multi-line instruction DSL for live journey tests",
    )
    viewport_mode: str = Field(default="desktop", examples=["desktop", "mobile"])
    headed: Optional[bool] = Field(
        default=None,
        description="Show visible browser during journey tests (default: QA_HEADLESS=false)",
    )

    @field_validator("mode")
    @classmethod
    def _validate_mode(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in ("url", "github"):
            raise ValueError("mode must be 'url' or 'github'")
        return value

    @field_validator("viewport_mode")
    @classmethod
    def _validate_viewport(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in ("desktop", "mobile"):
            raise ValueError("viewport_mode must be 'desktop' or 'mobile'")
        return value

    @field_validator("target")
    @classmethod
    def _validate_target(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("target is required")
        return value


class ScanStartResponse(BaseModel):
    """Response when a live scan is started."""

    scan_id: str
    report_id: str
    status: str
    events_url: str
    scan_url: str
    workspace_url: str
