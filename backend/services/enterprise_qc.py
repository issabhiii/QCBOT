"""Enterprise QC post-processing — aggregates all QC dimensions into the report."""

from __future__ import annotations

from typing import Any, Callable, List, Optional

from ..config import QC_CONFIG
from ..logging_config import get_logger
from ..models import Finding, Report
from .accessibility_analyzer import build_accessibility_summary
from .browser_matrix import run_browser_matrix, run_device_matrix
from .console_analyzer import analyze_console_messages, collect_console_logs
from .content_checker import build_content_summary, check_content
from .high_trust import apply_high_trust_partition, is_high_trust_mode
from .journey_runner import run_journey_tests
from .lighthouse_runner import run_lighthouse_audits
from .link_checker import check_broken_links
from .qc_categories import assign_qc_priority, build_qc_sections
from .security_audit import build_security_summary, run_security_audit

logger = get_logger(__name__)

PhaseRunner = Callable[[str, Callable[[], Any]], Any]
OnFindings = Callable[[List[Finding]], None]
ProgressCb = Callable[[str, str], None]


def _invoke_phase(
    phase: str,
    fn: Callable[[], Any],
    phase_runner: Optional[PhaseRunner],
) -> Any:
    if phase_runner:
        return phase_runner(phase, fn)
    return fn()


def _set_progress(progress_cb: Optional[ProgressCb], key: str, status: str) -> None:
    if progress_cb:
        progress_cb(key, status)


def _publish_findings(
    findings: List[Finding],
    on_findings: Optional[OnFindings],
) -> None:
    if findings and on_findings:
        on_findings(findings)


def run_enterprise_qc(
    report: Report,
    seed_url: str,
    browser=None,
    phase_runner: Optional[PhaseRunner] = None,
    on_findings: Optional[OnFindings] = None,
    progress_cb: Optional[ProgressCb] = None,
) -> Report:
    """Run all enterprise QC passes and populate report sections.

    Individual passes are isolated — a failure in Lighthouse or device matrix
    must not abort the scan or mark it failed.
    """
    pages = report.pages
    extra_findings: List[Finding] = []
    qc_warnings: List[str] = []

    _set_progress(progress_cb, "network", "running")
    try:
        link_findings = _invoke_phase("link_check", lambda: check_broken_links(pages, seed_url), phase_runner)
        if link_findings is None:
            link_findings = []
        extra_findings.extend(link_findings)
        _publish_findings(link_findings, on_findings)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Broken link check failed: %s", exc)
        qc_warnings.append(f"link_check: {exc}")
    _set_progress(progress_cb, "network", "completed")

    try:
        console_findings = _invoke_phase(
            "console_analysis", lambda: analyze_console_messages(pages), phase_runner
        )
        if console_findings is None:
            console_findings = []
        extra_findings.extend(console_findings)
        _publish_findings(console_findings, on_findings)
        report.console_logs = collect_console_logs(pages)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Console analysis failed: %s", exc)
        qc_warnings.append(f"console: {exc}")

    _set_progress(progress_cb, "security", "running")
    try:
        security_findings = _invoke_phase(
            "security_audit", lambda: run_security_audit(pages, seed_url), phase_runner
        )
        if security_findings is None:
            security_findings = []
        extra_findings.extend(security_findings)
        _publish_findings(security_findings, on_findings)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Security audit failed: %s", exc)
        qc_warnings.append(f"security: {exc}")
    _set_progress(progress_cb, "security", "completed")

    _set_progress(progress_cb, "interaction_testing", "running")
    try:
        content_result = _invoke_phase("content_qa", lambda: check_content(pages), phase_runner)
        if content_result is not None:
            extra_findings.extend(content_result.findings)
            _publish_findings(content_result.findings, on_findings)
            report.content_summary = build_content_summary(content_result)
            report.content_suggestions = content_result.suggestions
    except Exception as exc:  # noqa: BLE001
        logger.warning("Content QA failed: %s", exc)
        qc_warnings.append(f"content: {exc}")
    _set_progress(progress_cb, "interaction_testing", "completed")

    if report.special_tests or report.custom_instructions:
        try:
            journey_payload = _invoke_phase(
                "journey_tests",
                lambda: run_journey_tests(
                    seed_url,
                    report.special_tests,
                    browser=browser,
                    report_id=report.report_id,
                    custom_instructions=report.custom_instructions,
                    viewport_mode=getattr(report, "viewport_mode", "desktop") or "desktop",
                    headed=getattr(report, "headed", None),
                ),
                phase_runner,
            )
            if journey_payload is not None:
                journey_results, journey_findings = journey_payload
                report.journey_results = journey_results
                if journey_results:
                    last = journey_results[-1]
                    report.journey_evidence = {
                        "video_path": last.get("video_path"),
                        "trace_path": last.get("trace_path"),
                        "step_details": last.get("step_details", []),
                    }
                extra_findings.extend(journey_findings)
                _publish_findings(journey_findings, on_findings)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Journey tests failed: %s", exc)
            qc_warnings.append(f"journey: {exc}")

    if QC_CONFIG.enable_lighthouse and seed_url.startswith("http"):
        _set_progress(progress_cb, "performance", "running")
        try:
            lh_payload = _invoke_phase(
                "lighthouse",
                lambda: run_lighthouse_audits(seed_url, report.report_id),
                phase_runner,
            )
            if lh_payload is not None:
                lh_results, lh_findings = lh_payload
                report.lighthouse_results = lh_results
                if is_high_trust_mode():
                    report.diagnostic_findings.extend([f.to_dict() for f in lh_findings])
                else:
                    extra_findings.extend(lh_findings)
                    _publish_findings(lh_findings, on_findings)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Lighthouse audit failed: %s", exc)
            report.lighthouse_results = [{"status": "skipped", "reason": str(exc)}]
            qc_warnings.append(f"lighthouse: {exc}")
        _set_progress(progress_cb, "performance", "completed")

    _set_progress(progress_cb, "performance", "running")
    try:
        bm_payload = _invoke_phase(
            "browser_matrix",
            lambda: run_browser_matrix(seed_url, pages, browser=browser),
            phase_runner,
        )
        if bm_payload is not None:
            bm, bm_findings = bm_payload
            report.browser_matrix = bm
            if is_high_trust_mode():
                report.diagnostic_findings.extend([f.to_dict() for f in bm_findings])
            else:
                extra_findings.extend(bm_findings)
                _publish_findings(bm_findings, on_findings)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Browser matrix failed: %s", exc)
        report.browser_matrix = [{"status": "skipped", "reason": str(exc)}]
        qc_warnings.append(f"browser_matrix: {exc}")

    try:
        dm_payload = _invoke_phase(
            "device_matrix",
            lambda: run_device_matrix(seed_url, pages=pages, browser=browser),
            phase_runner,
        )
        if dm_payload is not None:
            dm, dm_findings = dm_payload
            report.device_matrix = dm
            extra_findings.extend(dm_findings)
            _publish_findings(dm_findings, on_findings)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Device matrix failed: %s", exc)
        report.device_matrix = [{"status": "skipped", "reason": str(exc)}]
        qc_warnings.append(f"device_matrix: {exc}")
    _set_progress(progress_cb, "performance", "completed")

    report.findings.extend(extra_findings)

    for finding in report.findings:
        if not finding.qc_priority:
            finding.qc_priority = assign_qc_priority(finding)

    report.accessibility_summary = build_accessibility_summary(report.findings, pages)
    report.security_summary = build_security_summary(report.findings)

    if qc_warnings:
        report.qc_sections = report.qc_sections or {}
        report.qc_sections["warnings"] = qc_warnings

    return report


def finalize_qc_sections(report: Report) -> Report:
    """Partition findings for high-trust reporting and build qc_sections."""
    from .developer_appendix import partition_developer_appendix
    from .finding_normalizer import partition_visual_suggestions
    from .release_readiness import apply_release_readiness
    from .trust_filter import apply_trust_filter

    prior_warnings = (report.qc_sections or {}).get("warnings", [])

    pre_partition, visual_only = partition_visual_suggestions(report.findings)
    partition = apply_high_trust_partition(pre_partition, visual_suggestions=visual_only)

    all_candidates: List[Finding] = (
        list(partition.objective)
        + list(partition.diagnostics)
        + list(partition.content_qa)
    )
    production_candidates, developer_appendix = partition_developer_appendix(all_candidates)
    trusted, suppressed = apply_trust_filter(production_candidates)

    release = apply_release_readiness(trusted, journey_results=report.journey_results)

    report.findings = release.production_defects
    report.normalized_finding_count = len(release.production_defects)
    report.displayed_finding_count = len(release.production_defects)

    from .root_cause_enricher import enrich_root_causes

    enrich_root_causes(report.findings)
    report.hidden_finding_count = (
        len(partition.raw_observations)
        + len(partition.suggestions)
        + len(visual_only)
        + len(release.accessibility_findings)
        + len(release.compliance_notes)
        + len(release.business_risks)
        + len(suppressed)
        + len(developer_appendix)
    )
    report.low_confidence_finding_count = sum(
        1 for f in release.production_defects if (f.confidence_level or "") == "needs_review"
    )
    report.visual_suggestions = [f.to_dict() for f in partition.suggestions]
    report.diagnostic_findings = [f.to_dict() for f in partition.diagnostics] + list(
        report.diagnostic_findings or []
    )
    report.raw_observation_findings = [f.to_dict() for f in partition.raw_observations]
    report.content_findings = [f.to_dict() for f in partition.content_qa]

    report.qc_sections = build_qc_sections(
        findings=release.production_defects,
        visual_suggestions=report.visual_suggestions,
        journey_results=report.journey_results,
        lighthouse_results=report.lighthouse_results,
        browser_matrix=report.browser_matrix,
        device_matrix=report.device_matrix,
        console_logs=report.console_logs,
        accessibility_summary=report.accessibility_summary,
        security_summary=report.security_summary,
        content_summary=report.content_summary,
        diagnostic_findings=report.diagnostic_findings,
        raw_observation_findings=report.raw_observation_findings,
        content_findings=report.content_findings,
        raw_observation_count=report.raw_observation_count,
        release_summary=release.summary,
        business_risk_findings=[f.to_dict() for f in release.business_risks],
        accessibility_findings=[f.to_dict() for f in release.accessibility_findings],
        compliance_findings=[f.to_dict() for f in release.compliance_notes],
        developer_appendix=[f.to_dict() for f in developer_appendix],
        trust_suppressed=[f.to_dict() for f in suppressed],
    )
    if prior_warnings:
        report.qc_sections["warnings"] = prior_warnings

    return report
