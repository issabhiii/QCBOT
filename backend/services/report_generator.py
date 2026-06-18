"""Report generation: machine-readable JSON and executive-friendly HTML.

JSON is written verbatim from :meth:`Report.to_dict`. HTML is rendered with
Jinja2 from ``templates/report.html.j2``. Screenshots are referenced via the
``/screenshots/`` route the API exposes, so reports render correctly when served.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from ..config import REPORTS_DIR, TEMPLATES_DIR
from ..logging_config import get_logger
from ..models import Finding, Report, Severity

logger = get_logger(__name__)

_RECOMMENDATION_LIBRARY = {
    "functional": "Add regression tests for broken interactions and verify navigation paths.",
    "network": "Resolve 4xx/5xx responses and optimise slow endpoints (caching, pagination).",
    "accessibility": "Fix WCAG violations: labels, alt text, contrast and keyboard support.",
    "layout": "Tighten section spacing and eliminate horizontal overflow.",
    "responsive": "Audit breakpoints; fix off-screen, clipped and overlapping elements.",
    "console": "Eliminate runtime JS errors, hydration mismatches and failed asset loads.",
    "static_code": "Address code smells, remove secrets from source and fix a11y in markup.",
}

_SEVERITY_COLORS = {
    "INFO": "#546e7a",
    "CRITICAL": "#b00020",
    "HIGH": "#e65100",
    "MEDIUM": "#f9a825",
    "LOW": "#2e7d32",
}

_REPORT_LIMITS = {
    "critical_high": 25,
    "medium": 20,
    "responsive": 15,
    "functional": 15,
    "performance": 10,
    "security": 10,
    "accessibility": 20,
    "informational": 15,
    "appendix": 40,
}


class ReportGenerator:
    """Render reports to disk."""

    def __init__(self, reports_dir: Path = REPORTS_DIR, templates_dir: Path = TEMPLATES_DIR) -> None:
        self._reports_dir = Path(reports_dir)
        self._templates_dir = Path(templates_dir)
        self._reports_dir.mkdir(parents=True, exist_ok=True)
        self._env = self._build_env()

    def _build_env(self):
        from jinja2 import Environment, FileSystemLoader, select_autoescape

        env = Environment(
            loader=FileSystemLoader(str(self._templates_dir)),
            autoescape=select_autoescape(["html", "xml"]),
        )
        env.filters["sev_color"] = lambda s: _SEVERITY_COLORS.get(str(s).upper(), "#555")
        return env

    def generate_json(self, report: Report) -> Path:
        path = self._reports_dir / f"{report.report_id}.json"
        path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
        logger.info("Wrote JSON report %s", path)
        return path

    def _build_report_view(self, report: Report) -> Dict[str, Any]:
        """Structure findings for compact, manager-friendly HTML."""
        qc = report.qc_sections or {}
        exec_summary = qc.get("executive_summary", {})
        categorized = qc.get("categorized_findings", {})
        buckets = qc.get("bucketed_findings", {})

        production = report.sorted_findings()
        critical_high = [f for f in production if f.severity in (Severity.CRITICAL, Severity.HIGH)]
        medium = [f for f in production if f.severity == Severity.MEDIUM]

        def _shot(f: Finding) -> str:
            ev = f.evidence or {}
            return (
                ev.get("display_screenshot_path")
                or ev.get("crop_path")
                or ev.get("annotated_screenshot_path")
                or f.screenshot
                or ""
            )

        def _pack(findings: List[Finding], limit: int) -> List[Dict[str, Any]]:
            out = []
            for f in findings[:limit]:
                out.append({
                    "finding": f,
                    "screenshot": _shot(f),
                    "affected_pages": f.affected_pages or ([f.page_url] if f.page_url else []),
                    "page_details": (f.evidence or {}).get("affected_page_details", []),
                })
            return out

        a11y_raw = buckets.get("accessibility_findings", [])
        a11y_summary = report.accessibility_summary or {}

        return {
            "exec": exec_summary,
            "category_counts": exec_summary.get("category_counts", {}),
            "critical_high": _pack(critical_high, _REPORT_LIMITS["critical_high"]),
            "medium": _pack(medium, _REPORT_LIMITS["medium"]),
            "responsive": categorized.get("responsive", [])[: _REPORT_LIMITS["responsive"]],
            "functional": categorized.get("functional", [])[: _REPORT_LIMITS["functional"]],
            "performance": categorized.get("performance", [])[: _REPORT_LIMITS["performance"]],
            "security": categorized.get("security", [])[: _REPORT_LIMITS["security"]],
            "accessibility": a11y_raw[: _REPORT_LIMITS["accessibility"]],
            "informational": categorized.get("informational", [])[: _REPORT_LIMITS["informational"]],
            "appendix": _pack(production, _REPORT_LIMITS["appendix"]),
            "a11y_summary": a11y_summary,
            "total_production": len(production),
            "truncated": {
                "critical_high": len(critical_high) > _REPORT_LIMITS["critical_high"],
                "medium": len(medium) > _REPORT_LIMITS["medium"],
            },
        }

    def generate_html(self, report: Report) -> Path:
        template = self._env.get_template("report.html.j2")
        recommendations = {
            ftype: _RECOMMENDATION_LIBRARY.get(ftype, "")
            for ftype in report.type_breakdown()
        }
        html = template.render(
            report=report,
            summary=report.summary(),
            findings=report.sorted_findings(),
            report_view=self._build_report_view(report),
            recommendations=recommendations,
            severity_colors=_SEVERITY_COLORS,
        )
        path = self._reports_dir / f"{report.report_id}.html"
        path.write_text(html, encoding="utf-8")
        logger.info("Wrote HTML report %s", path)
        return path

    def generate(self, report: Report) -> Report:
        """Generate both formats and record paths on the report."""
        report.json_path = str(self.generate_json(report))
        try:
            report.html_path = str(self.generate_html(report))
        except Exception as exc:  # noqa: BLE001
            logger.error("HTML report generation failed: %s", exc)
        return report
