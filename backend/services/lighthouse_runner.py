"""Lighthouse audit integration via Node CLI."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..config import QC_CONFIG
from ..logging_config import get_logger
from ..models import Finding, FindingType, Severity
from .timed_task import run_timed_task

logger = get_logger(__name__)

_CATEGORIES = ("performance", "accessibility", "best-practices", "seo")


def run_lighthouse_audits(url: str, report_id: str) -> tuple[List[Dict[str, Any]], List[Finding]]:
    """Run Lighthouse for configured devices; return results and grouped findings."""
    if not QC_CONFIG.enable_lighthouse:
        return [], []

    if not shutil.which("npx"):
        logger.info("npx not available — skipping Lighthouse")
        return [{"status": "skipped", "reason": "npx not available"}], []

    results: List[Dict[str, Any]] = []
    findings: List[Finding] = []

    for device in QC_CONFIG.lighthouse_devices:
        audit = run_timed_task(
            f"lighthouse:{device}",
            lambda d=device: _run_single(url, d, report_id),
        )
        if audit:
            results.append(audit)
            findings.extend(_findings_from_audit(audit, url))

    return results, findings


def _run_single(url: str, device: str, report_id: str) -> Optional[Dict[str, Any]]:
    with tempfile.TemporaryDirectory() as tmp:
        out_path = Path(tmp) / f"lighthouse_{device}.json"
        cmd = [
            "npx",
            "--yes",
            "lighthouse",
            url,
            "--output=json",
            f"--output-path={out_path}",
            "--chrome-flags=--headless --no-sandbox",
            "--quiet",
        ]
        if device == "mobile":
            cmd.append("--form-factor=mobile")
        else:
            cmd.append("--preset=desktop")

        try:
            subprocess.run(
                cmd,
                timeout=min(QC_CONFIG.lighthouse_timeout_seconds, QC_CONFIG.pass_timeout_seconds),
                capture_output=True,
                check=False,
            )
            if not out_path.is_file():
                return {"url": url, "device": device, "status": "failed", "reason": "no output"}
            data = json.loads(out_path.read_text(encoding="utf-8"))
            return _parse_lighthouse_json(data, url, device)
        except subprocess.TimeoutExpired:
            return {"url": url, "device": device, "status": "timeout"}
        except Exception as exc:  # noqa: BLE001
            logger.debug("Lighthouse failed: %s", exc)
            return {"url": url, "device": device, "status": "failed", "reason": str(exc)}


def _parse_lighthouse_json(data: Dict, url: str, device: str) -> Dict[str, Any]:
    cats = data.get("categories", {})
    audits = data.get("audits", {})
    scores = {}
    for cat in _CATEGORIES:
        entry = cats.get(cat, {})
        scores[cat] = round((entry.get("score") or 0) * 100)

    metrics = {}
    for key, audit_key in (
        ("lcp", "largest-contentful-paint"),
        ("cls", "cumulative-layout-shift"),
        ("tbt", "total-blocking-time"),
        ("speed_index", "speed-index"),
    ):
        audit = audits.get(audit_key, {})
        if audit:
            metrics[key] = audit.get("displayValue") or audit.get("numericValue")

    opportunities = []
    for audit_id, audit in audits.items():
        if audit.get("score") is not None and audit.get("score") < 0.9:
            details = audit.get("details", {})
            if details.get("type") == "opportunity":
                opportunities.append({
                    "id": audit_id,
                    "title": audit.get("title"),
                    "savings": details.get("overallSavingsMs"),
                })
        if len(opportunities) >= 5:
            break

    return {
        "url": url,
        "device": device,
        "status": "completed",
        "scores": scores,
        "metrics": metrics,
        "opportunities": opportunities,
    }


def _findings_from_audit(audit: Dict[str, Any], url: str) -> List[Finding]:
    if audit.get("status") != "completed":
        return []
    findings: List[Finding] = []
    labels = {
        "performance": "Lighthouse Performance below threshold",
        "accessibility": "Lighthouse Accessibility below threshold",
        "best-practices": "Lighthouse Best Practices below threshold",
        "seo": "Lighthouse SEO below threshold",
    }
    for cat, title in labels.items():
        score = (audit.get("scores", {}).get(cat) or 100) / 100.0
        if score >= QC_CONFIG.lighthouse_medium_threshold:
            continue
        severity = Severity.HIGH if score < QC_CONFIG.lighthouse_high_threshold else Severity.MEDIUM
        findings.append(
            Finding(
                type=FindingType.LIGHTHOUSE,
                severity=severity,
                title=title,
                description=f"{cat} score {int(score * 100)} on {audit.get('device', 'desktop')}.",
                recommendation="Review Lighthouse opportunities and diagnostics.",
                page_url=url,
                evidence={"scores": audit.get("scores"), "metrics": audit.get("metrics"), "device": audit.get("device")},
                qc_priority="P1",
            )
        )
    return findings
