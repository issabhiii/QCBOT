"""Central configuration for the QA Agent platform.

All paths and tunable thresholds live here so that behaviour can be adjusted
without touching business logic. Values can be overridden through environment
variables, which keeps the system 12-factor friendly while still working with
zero configuration out of the box.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Tuple

# --------------------------------------------------------------------------- #
# Filesystem layout
# --------------------------------------------------------------------------- #
BACKEND_DIR: Path = Path(__file__).resolve().parent
PROJECT_ROOT: Path = BACKEND_DIR.parent

REPORTS_DIR: Path = Path(os.getenv("QA_REPORTS_DIR", BACKEND_DIR / "reports"))
SCREENSHOTS_DIR: Path = Path(os.getenv("QA_SCREENSHOTS_DIR", BACKEND_DIR / "screenshots"))
EVIDENCE_DIR: Path = Path(os.getenv("QA_EVIDENCE_DIR", BACKEND_DIR / "evidence"))
TEMP_REPOS_DIR: Path = Path(os.getenv("QA_TEMP_REPOS_DIR", BACKEND_DIR / "temp_repos"))
TEMPLATES_DIR: Path = BACKEND_DIR / "templates"
DATABASE_PATH: Path = Path(os.getenv("QA_DATABASE_PATH", BACKEND_DIR / "qa_agent.db"))


def ensure_directories() -> None:
    """Create all runtime directories. Safe to call multiple times."""
    for directory in (REPORTS_DIR, SCREENSHOTS_DIR, EVIDENCE_DIR, TEMP_REPOS_DIR):
        directory.mkdir(parents=True, exist_ok=True)


# --------------------------------------------------------------------------- #
# Viewport definitions used for responsive testing
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Viewport:
    """A named browser viewport."""

    name: str
    width: int
    height: int

    @property
    def label(self) -> str:
        return f"{self.name} ({self.width}x{self.height})"


VIEWPORTS: Tuple[Viewport, ...] = (
    Viewport("desktop", 1440, 900),
    Viewport("tablet", 1024, 768),
    Viewport("mobile", 390, 844),
)


# --------------------------------------------------------------------------- #
# Tunable analysis thresholds
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Thresholds:
    """Rule thresholds for deterministic analysis."""

    # Max number of internal pages to crawl in a single run.
    max_pages: int = int(os.getenv("QA_MAX_PAGES", "25"))
    # Max crawl depth from the seed URL.
    max_depth: int = int(os.getenv("QA_MAX_DEPTH", "2"))
    # Page navigation timeout in milliseconds.
    nav_timeout_ms: int = int(os.getenv("QA_NAV_TIMEOUT_MS", "30000"))
    # A page slower than this (ms) is flagged as a slow load.
    slow_load_ms: int = int(os.getenv("QA_SLOW_LOAD_MS", "4000"))
    # An API/network request slower than this (ms) is flagged.
    slow_request_ms: int = int(os.getenv("QA_SLOW_REQUEST_MS", "2000"))
    # Vertical gap (px) between content blocks considered "excessive empty space".
    max_vertical_gap_px: int = int(os.getenv("QA_MAX_VERTICAL_GAP_PX", "250"))
    # Tolerance (px) before horizontal overflow is reported.
    overflow_tolerance_px: int = int(os.getenv("QA_OVERFLOW_TOLERANCE_PX", "4"))


THRESHOLDS = Thresholds()


# --------------------------------------------------------------------------- #
# Enterprise QC configuration
# --------------------------------------------------------------------------- #
def _env_bool(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).lower() in ("1", "true", "yes")


def _env_csv(name: str, default: str) -> Tuple[str, ...]:
    return tuple(x.strip() for x in os.getenv(name, default).split(",") if x.strip())


@dataclass(frozen=True)
class QCConfig:
    """Enterprise QC feature toggles and limits."""

    # Subjective layout demotion
    enable_subjective_layout: bool = _env_bool("QA_ENABLE_SUBJECTIVE_LAYOUT", "false")
    enable_visual_suggestions: bool = _env_bool("QA_ENABLE_VISUAL_SUGGESTIONS", "false")

    # Lighthouse
    enable_lighthouse: bool = _env_bool("QA_ENABLE_LIGHTHOUSE", "true")
    lighthouse_devices: Tuple[str, ...] = _env_csv("QA_LIGHTHOUSE_DEVICE", "desktop,mobile")
    lighthouse_timeout_seconds: int = int(os.getenv("QA_LIGHTHOUSE_TIMEOUT", "60"))

    # Cross-browser / device matrix
    browsers: Tuple[str, ...] = _env_csv("QA_BROWSERS", "chromium")
    devices: Tuple[str, ...] = _env_csv(
        "QA_DEVICES", "desktop,iPhone14,Pixel7,iPad,GalaxyS20"
    )

    # Content QA
    max_content_findings: int = int(os.getenv("QA_MAX_CONTENT_FINDINGS", "10"))
    global_dictionary_path: Path = BACKEND_DIR / "config" / "global_dictionary.txt"
    content_dictionary_path: Path = BACKEND_DIR / "data" / "content_dictionary.txt"  # legacy

    # Report mode
    report_mode: str = os.getenv("QA_REPORT_MODE", "high_trust")
    group_broken_assets: bool = _env_bool("QA_GROUP_BROKEN_ASSETS", "true")

    # Per-task timeout (seconds) — any single operation exceeding this is skipped
    pass_timeout_seconds: int = int(os.getenv("QA_PASS_TIMEOUT_SECONDS", "15"))
    # Spatial suppression radius (px) for duplicate findings within same visual area.
    spatial_suppression_radius_px: int = int(os.getenv("QA_SPATIAL_SUPPRESSION_RADIUS_PX", "500"))
    # Hard cap per finding type per page to avoid report flooding.
    max_findings_per_type_per_page: int = int(os.getenv("QA_MAX_FINDINGS_PER_TYPE_PER_PAGE", "8"))
    # Grace period for image readiness checks before broken-asset audit.
    image_load_grace_ms: int = int(os.getenv("QA_IMAGE_LOAD_GRACE_MS", "3000"))
    # Verbose finding trace logs + full DOM snippets in debug_trace.json
    debug_findings: bool = _env_bool("QA_DEBUG_FINDINGS", "false")

    # Long-run / overnight foundation (config only)
    scan_budget_minutes: int = int(os.getenv("QA_SCAN_BUDGET_MINUTES", "60"))
    rate_limit_ms: int = int(os.getenv("QA_RATE_LIMIT_MS", "500"))
    respect_robots: bool = _env_bool("QA_RESPECT_ROBOTS", "true")
    checkpointing: bool = _env_bool("QA_CHECKPOINTING", "true")

    # Lighthouse score thresholds
    lighthouse_high_threshold: float = 0.5
    lighthouse_medium_threshold: float = 0.8


QC_CONFIG = QCConfig()


# --------------------------------------------------------------------------- #
# Optional AI verification (Phase 2 — disabled by default)
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class AIConfig:
    """Local LLM verification via Ollama."""

    enabled: bool = os.getenv("QA_AI_ENABLED", "false").lower() in ("1", "true", "yes")
    provider: str = os.getenv("QA_AI_PROVIDER", "ollama")
    model: str = os.getenv("QA_AI_MODEL", "qwen2.5-coder:7b")
    ollama_url: str = os.getenv("QA_OLLAMA_URL", "http://localhost:11434")
    timeout_seconds: float = float(os.getenv("QA_AI_TIMEOUT_SECONDS", "60"))
    max_findings: int = int(os.getenv("QA_AI_MAX_FINDINGS", "25"))
    worker_count: int = int(os.getenv("QA_AI_WORKERS", "2"))


AI_CONFIG = AIConfig()


# --------------------------------------------------------------------------- #
# Live browser / journey execution (headed mode, video, geometry validation)
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class BrowserConfig:
    """Playwright session options for journey tests and PR workflows."""

    # False = visible browser window so operators can watch the bot work locally.
    headless: bool = _env_bool("QA_HEADLESS", "false")
    slow_mo_ms: int = int(os.getenv("QA_SLOW_MO_MS", "75"))
    swipe_min_delta_px: int = int(os.getenv("QA_SWIPE_MIN_DELTA_PX", "50"))
    journey_viewport_desktop: Tuple[int, int] = (1280, 800)
    journey_viewport_mobile: Tuple[int, int] = (390, 844)


BROWSER_CONFIG = BrowserConfig()


# --------------------------------------------------------------------------- #
# GitHub mode deployment discovery
# --------------------------------------------------------------------------- #
ALLOW_LOCALHOST_DEPLOYMENT: bool = os.getenv(
    "QA_ALLOW_LOCALHOST_DEPLOYMENT", "false"
).lower() in ("1", "true", "yes")
DEPLOY_PROBE_TIMEOUT_SECONDS: float = float(os.getenv("QA_DEPLOY_PROBE_TIMEOUT_SECONDS", "15"))


# --------------------------------------------------------------------------- #
# Static analysis configuration
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class StaticAnalysisConfig:
    """Configuration for the static code analysis agent."""

    # Directories that should never be scanned.
    ignored_dirs: frozenset = field(
        default_factory=lambda: frozenset(
            {
                "node_modules",
                ".git",
                ".next",
                "dist",
                "build",
                "out",
                ".venv",
                "venv",
                "__pycache__",
                ".turbo",
                "coverage",
                ".cache",
                ".svelte-kit",
                ".nuxt",
            }
        )
    )
    # Max file size (bytes) to read for static analysis.
    max_file_bytes: int = 1_000_000
    # File extensions analysed as JS/TS/JSX/TSX.
    web_extensions: frozenset = field(
        default_factory=lambda: frozenset({".js", ".jsx", ".ts", ".tsx", ".vue", ".svelte", ".astro"})
    )
    python_extensions: frozenset = field(default_factory=lambda: frozenset({".py"}))


STATIC_CONFIG = StaticAnalysisConfig()


# --------------------------------------------------------------------------- #
# Network / crawl guards
# --------------------------------------------------------------------------- #
USER_AGENT: str = os.getenv(
    "QA_USER_AGENT",
    "QA-Agent/1.0 (+https://github.com/qa-agent) deterministic-testing-bot",
)

# Hosts cloning is restricted to, to avoid SSRF-style abuse. Empty == allow all.
ALLOWED_GIT_HOSTS: List[str] = [
    h.strip()
    for h in os.getenv("QA_ALLOWED_GIT_HOSTS", "github.com,gitlab.com,bitbucket.org").split(",")
    if h.strip()
]

# Recommendations keyed by finding type, surfaced in reports.
DEFAULT_RECOMMENDATIONS: Dict[str, str] = {
    "functional": "Verify the interaction manually and add an automated regression test.",
    "network": "Investigate the failing/slow request and add retry or caching where appropriate.",
    "accessibility": "Follow the WCAG 2.1 guidance referenced by the rule and re-run the audit.",
    "layout": "Review the responsive CSS for the affected breakpoint.",
    "responsive": "Check container widths, overflow rules and media queries for this viewport.",
    "console": "Resolve the underlying runtime error surfaced in the browser console.",
    "static_code": "Address the flagged code smell and re-run the static analyzer.",
}
