"""Pipeline orchestration.



The :class:`QAOrchestrator` wires the agents together into the two

supported flows:



* **URL mode** - explore the live site, then run the testing agent.

* **GitHub mode** - clone & analyse the repo, run static analysis, optionally

  test a deploy URL, then attribute findings to source files.



It owns run lifecycle (status transitions, error capture, cleanup) and is the

single seam an AI layer would plug into later (e.g. to prioritise findings or

synthesise test plans) without touching the agents themselves.

"""



from __future__ import annotations



from pathlib import Path

from typing import List, Optional



from .agents.attribution_agent import AttributionAgent

from .agents.exploration_agent import ExplorationAgent

from .agents.repo_agent import RepoAgent

from .agents.reporting_agent import ReportingAgent

from .agents.static_analysis_agent import StaticAnalysisAgent

from .agents.testing_agent import TestingAgent

from .database import ReportStore

from .logging_config import get_logger

from .models import Finding, Report, RunMode, RunStatus, new_report_id

from .services.parallel_ai_reviewer import (
    enqueue_ai_review,
    finish_parallel_ai,
    start_parallel_ai,
)

from .services.bbox_enricher import enrich_findings_with_bboxes

from .services.event_bus import emit_scan_event, scan_registry, update_scan_state

from .services.deployment_discovery import discover_deployment

from .services.github_service import GitHubService

from .services.playwright_service import PlaywrightExplorer

from .services.source_attribution import enrich_findings

from .services.source_snippets import build_source_cache



logger = get_logger(__name__)





class QAOrchestrator:

    """Coordinate agents to execute a full QA run."""



    def __init__(

        self,

        store: Optional[ReportStore] = None,

        exploration_agent: Optional[ExplorationAgent] = None,

        testing_agent: Optional[TestingAgent] = None,

        repo_agent: Optional[RepoAgent] = None,

        static_agent: Optional[StaticAnalysisAgent] = None,

        reporting_agent: Optional[ReportingAgent] = None,

        attribution_agent: Optional[AttributionAgent] = None,

        cleanup_repos: bool = True,

    ) -> None:

        self._store = store or ReportStore()

        self._exploration = exploration_agent or ExplorationAgent()

        self._testing = testing_agent or TestingAgent()

        self._repo = repo_agent or RepoAgent()

        self._static = static_agent or StaticAnalysisAgent()

        self._reporting = reporting_agent or ReportingAgent(store=self._store)

        self._attribution = attribution_agent or AttributionAgent()

        self._cleanup_repos = cleanup_repos



    # ------------------------------------------------------------------ #

    def create_pending(self, mode: RunMode, target: str) -> Report:

        """Create and persist a pending report, returning it immediately."""

        report = Report(report_id=new_report_id(), mode=mode, target=target)

        self._store.save(report.to_dict())

        return report



    # ------------------------------------------------------------------ #

    def run_url(
        self,
        url: str,
        report: Optional[Report] = None,
        special_tests: Optional[List[str]] = None,
    ) -> Report:
        report = report or self.create_pending(RunMode.URL, url)
        report.special_tests = special_tests or report.special_tests or []

        report.status = RunStatus.RUNNING

        self._store.save(report.to_dict())

        logger.info("URL run %s started for %s", report.report_id, url)

        from .services.finding_trace import start_trace

        start_trace(report.report_id, url)

        self._set_progress(report.report_id, exploration="running")

        start_parallel_ai(report.report_id)

        try:

            emit_scan_event("phase_started", "Starting exploration", {"phase": "exploration"})

            pages = self._exploration.explore(url, report.report_id)
            report.pages = pages or []

            self._set_progress(report.report_id, exploration="completed")
            emit_scan_event(
                "phase_completed",
                f"Exploration finished — {len(report.pages)} pages",
                {"phase": "exploration", "pages": len(report.pages)},
            )

            self._set_progress(
                report.report_id,
                accessibility="running",
                layout="running",
                responsive="running",
                network="running",
                interaction_testing="running",
            )

            all_findings: List[Finding] = []
            for page_capture in report.pages:
                page_findings = self._testing.run_page(page_capture)
                if page_findings:
                    enriched = enrich_findings(page_findings, "")
                    all_findings.extend(enriched)
                    self._emit_raw_findings(report.report_id, enriched)

            report.findings = all_findings
            self._set_progress(
                report.report_id,
                accessibility="completed",
                layout="completed",
                responsive="completed",
                network="completed",
                interaction_testing="completed",
            )

            browser = None
            if report.special_tests or report.custom_instructions:
                browser = self._get_browser_instance(headed=report.headed)
            from .services.enterprise_qc import run_enterprise_qc

            def on_findings(batch: List[Finding]) -> None:
                report.findings.extend(batch)
                self._emit_raw_findings(report.report_id, batch)

            def progress_cb(key: str, status: str) -> None:
                self._set_progress(report.report_id, **{key: status})

            def phase_runner(phase: str, fn):
                from .services.timed_task import run_timed_task

                # Playwright must stay on the scan thread — no thread-pool wrapper.
                if phase in ("browser_matrix", "device_matrix", "journey_tests"):
                    try:
                        return fn()
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Phase %s failed: %s", phase, exc)
                        emit_scan_event("phase_failed", str(exc), {"phase": phase})
                        return None
                return run_timed_task(phase, fn)

            report = run_enterprise_qc(
                report,
                url,
                browser=browser,
                phase_runner=phase_runner,
                on_findings=on_findings,
                progress_cb=progress_cb,
            )
            if browser:
                try:
                    if hasattr(browser, "_qa_pw"):
                        browser.close()
                        browser._qa_pw.stop()  # type: ignore[attr-defined]
                    else:
                        browser.close()
                except Exception:  # noqa: BLE001
                    pass

            from .services.bbox_enricher import enrich_findings_with_bboxes

            enrich_findings_with_bboxes(report.findings, report.pages)
            from .services.evidence_capture import attach_evidence_pack

            attach_evidence_pack(
                report.findings, report.pages, report.report_id, emit_events=True
            )

            report.status = RunStatus.COMPLETED

        except Exception as exc:  # noqa: BLE001

            logger.exception("URL run %s failed", report.report_id)

            report.status = RunStatus.FAILED

            report.error = str(exc)

            emit_scan_event("scan_failed", str(exc), {"error": str(exc)})



        return self._finalize(report)



    # ------------------------------------------------------------------ #

    def run_github(self, repo_url: str, report: Optional[Report] = None) -> Report:

        report = report or self.create_pending(RunMode.GITHUB, repo_url)

        report.status = RunStatus.RUNNING

        self._store.save(report.to_dict())

        logger.info("GitHub run %s started for %s", report.report_id, repo_url)

        from .services.finding_trace import start_trace

        start_trace(report.report_id, repo_url)

        self._set_progress(report.report_id, repository_analysis="running")

        start_parallel_ai(report.report_id)

        emit_scan_event("scan_started", f"Scan started for {repo_url}", {"target": repo_url, "mode": "github"})



        local_path = None

        try:

            emit_scan_event("code_analysis", "Cloning repository", {"repo_url": repo_url})

            analysis = self._repo.analyze(repo_url)

            local_path = analysis.local_path

            report.repo_analysis = analysis

            self._set_progress(report.report_id, repository_analysis="completed")

            emit_scan_event(

                "code_analysis",

                f"Framework detected: {analysis.framework or 'unknown'}",

                {"framework": analysis.framework},

            )



            findings: List[Finding] = self._static.run(local_path)

            self._emit_raw_findings(report.report_id, findings)



            discovery = discover_deployment(Path(local_path), repo_url=analysis.repo_url or repo_url)
            report.deployment_discovery = discovery.to_dict()
            if state := scan_registry.get_state(report.report_id):
                state.deployment_discovery = report.deployment_discovery

            if discovery.runtime_scan_enabled and discovery.selected_url:
                deploy_url = discovery.selected_url
                logger.info("GitHub mode: testing deploy URL %s (%s)", deploy_url, discovery.method)
                emit_scan_event(
                    "runtime_scan_started",
                    f"Runtime QA against {deploy_url}",
                    {"url": deploy_url, "method": discovery.method},
                )
                self._set_progress(report.report_id, exploration="running")

                try:
                    pages = self._exploration.explore(deploy_url, report.report_id)
                    report.pages = pages
                    browser_findings = self._testing.run(pages)
                    self._emit_raw_findings(report.report_id, browser_findings)
                    findings.extend(browser_findings)
                    self._set_progress(
                        report.report_id,
                        exploration="completed",
                        accessibility="completed",
                        layout="completed",
                        responsive="completed",
                        network="completed",
                        interaction_testing="completed",
                    )
                except Exception as browser_exc:  # noqa: BLE001
                    logger.warning("Browser QA on deploy URL failed: %s", browser_exc)
            elif discovery.message:
                logger.info("GitHub mode: %s", discovery.message)

            report.findings = self._attribution.enrich(findings, local_path, analysis)

            report.source_cache = build_source_cache(report.findings, local_path)

            report.status = RunStatus.COMPLETED

        except Exception as exc:  # noqa: BLE001

            logger.exception("GitHub run %s failed", report.report_id)

            report.status = RunStatus.FAILED

            report.error = str(exc)

            emit_scan_event("scan_failed", str(exc), {"error": str(exc)})

        finally:

            if self._cleanup_repos and local_path:

                GitHubService.cleanup(local_path)



        return self._finalize(report)



    # ------------------------------------------------------------------ #

    def _finalize(self, report: Report) -> Report:

        from datetime import datetime, timezone

        from .services.bbox_enricher import enrich_findings_with_bboxes
        from .services.finding_normalizer import normalize_findings
        from .services.finding_trace import get_trace, stop_trace

        report.completed_at = datetime.now(timezone.utc).isoformat()

        self._set_progress(report.report_id, reporting="running")
        emit_scan_event("phase_started", "Generating report", {"phase": "reporting"})

        try:
            if report.findings:
                emit_scan_event(
                    "reporting_normalize",
                    f"Normalizing {len(report.findings)} observations",
                    {"count": len(report.findings)},
                )
                result = normalize_findings(report.findings, pages=report.pages)
                report.raw_observation_count = result["raw_observation_count"]
                report.suppressed_duplicate_count = result["suppressed_count"]
                report.findings = result["unique_findings"]
                report.normalized_finding_count = len(report.findings)

                from .services.enterprise_qc import finalize_qc_sections

                report = finalize_qc_sections(report)

                needs_evidence = any(
                    not (f.evidence or {}).get("annotated_screenshot_path") for f in report.findings
                )
                if needs_evidence:
                    emit_scan_event(
                        "reporting_evidence",
                        f"Attaching evidence for {report.normalized_finding_count} findings",
                        {"count": report.normalized_finding_count},
                    )
                    enrich_findings_with_bboxes(report.findings, report.pages)
                    from .services.evidence_capture import attach_evidence_pack

                    attach_evidence_pack(
                        report.findings,
                        report.pages,
                        report.report_id,
                        emit_events=True,
                    )

                emit_scan_event(
                    "reporting_ai_review",
                    "Finalizing AI review",
                    {"count": len(report.findings)},
                )
                report.findings, ai_review = finish_parallel_ai(
                    report.report_id, report.findings, pages=report.pages
                )
                report.ai_review = ai_review.to_dict()

                if state := scan_registry.get_state(report.report_id):
                    state.ai_review = report.ai_review
                    state.findings = [f.to_dict() for f in report.findings]
                    state.raw_observation_count = report.raw_observation_count
                    state.suppressed_duplicate_count = report.suppressed_duplicate_count
                    state.normalized_finding_count = report.normalized_finding_count

            bus = scan_registry.get_bus(report.report_id)

            if bus:
                report.events = bus.get_events()

                state = scan_registry.get_state(report.report_id)

                if state:
                    report.progress = state.progress.to_dict()

                    state.findings = [f.to_dict() for f in report.findings]

                    state.raw_observation_count = report.raw_observation_count

                    state.suppressed_duplicate_count = report.suppressed_duplicate_count

                    state.normalized_finding_count = report.normalized_finding_count

                    state.status = report.status.value
                    state.console_logs = report.console_logs
                    state.journey_results = report.journey_results
                    state.lighthouse_results = report.lighthouse_results
                    state.browser_matrix = report.browser_matrix
                    state.device_matrix = report.device_matrix
                    state.accessibility_summary = report.accessibility_summary
                    state.security_summary = report.security_summary
                    state.content_summary = report.content_summary
                    state.content_suggestions = report.content_suggestions
                    state.qc_sections = report.qc_sections
                    state.visual_suggestions = report.visual_suggestions
                    state.diagnostic_findings = report.diagnostic_findings
                    state.raw_observation_findings = report.raw_observation_findings
                    state.content_findings = report.content_findings

            emit_scan_event(
                "report_generated",
                "Report generated",
                {"report_id": report.report_id, "findings": len(report.findings)},
            )

            finalized = self._reporting.finalize(report)

            if report.status == RunStatus.COMPLETED:
                emit_scan_event(
                    "scan_completed",
                    f"Scan completed — {len(report.findings)} unique findings",
                    {
                        "report_id": report.report_id,
                        "raw_observations": report.raw_observation_count,
                        "total_findings": len(report.findings),
                        "suppressed_duplicates": report.suppressed_duplicate_count,
                    },
                )
            elif report.status == RunStatus.FAILED:
                emit_scan_event("scan_failed", report.error or "Scan failed", {"error": report.error})

            return finalized
        finally:
            self._set_progress(report.report_id, reporting="completed")
            if state := scan_registry.get_state(report.report_id):
                state.status = report.status.value
            emit_scan_event("phase_completed", "Report generation finished", {"phase": "reporting"})
            trace = get_trace()
            if trace:
                trace.set_pages(report.pages)
                trace.log_display_findings(report.findings)
                trace.run_sanity_checks(report.findings)
                trace.save()
                stop_trace()



    # ------------------------------------------------------------------ #

    @staticmethod
    def _get_browser_instance(headed: Optional[bool] = None):
        """Return a Playwright browser for matrix tests."""
        import concurrent.futures

        from ..config import BROWSER_CONFIG

        def _launch():
            from playwright.sync_api import sync_playwright  # type: ignore

            from .services.playwright_service import PlaywrightExplorer

            if not PlaywrightExplorer.is_available():
                return None
            pw = sync_playwright().start()
            headless = BROWSER_CONFIG.headless if headed is None else (not headed)
            browser = pw.chromium.launch(headless=headless, slow_mo=BROWSER_CONFIG.slow_mo_ms)
            browser._qa_pw = pw  # type: ignore[attr-defined]
            return browser

        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="qa-journey") as pool:
                return pool.submit(_launch).result(timeout=60)
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def _run_timed_phase(
        scan_id: str,
        phase: str,
        progress_running: dict,
        progress_done: dict,
        progress_error: dict,
        fn,
        timeout_sec: Optional[int] = None,
    ):
        from .config import QC_CONFIG
        from .models import Finding, FindingType, Severity
        from .services.pass_timeout import run_with_timeout

        limit = timeout_sec if timeout_sec is not None else QC_CONFIG.pass_timeout_seconds
        bus = scan_registry.get_bus(scan_id)

        if progress_running:
            QAOrchestrator._set_progress(scan_id, **progress_running)
        emit_scan_event("phase_started", f"Starting {phase}", {"phase": phase})

        result, err = run_with_timeout(fn, limit, phase, bus=bus)
        if err:
            emit_scan_event("phase_timeout", err, {"phase": phase, "task": phase})
            if progress_error:
                QAOrchestrator._set_progress(scan_id, **progress_error)
            timeout_finding = Finding(
                type=FindingType.FUNCTIONAL,
                severity=Severity.HIGH,
                title=f"{phase} took too long",
                description=err,
                recommendation="Check target responsiveness or raise QA_PASS_TIMEOUT_SECONDS.",
                evidence={"phase": phase, "timeout_seconds": limit},
            )
            QAOrchestrator._emit_raw_findings(scan_id, [timeout_finding])
            return None

        if progress_done:
            QAOrchestrator._set_progress(scan_id, **progress_done)
        emit_scan_event("phase_completed", f"Completed {phase}", {"phase": phase})
        return result

    @staticmethod
    def _set_progress(scan_id: str, **sections: str) -> None:

        state = scan_registry.get_state(scan_id)

        if state is None:

            return

        for key, value in sections.items():

            if hasattr(state.progress, key):

                setattr(state.progress, key, value)



    @staticmethod

    def _emit_raw_findings(scan_id: str, findings: List[Finding]) -> None:

        from .services.finding_trace import get_trace

        state = scan_registry.get_state(scan_id)
        trace = get_trace()

        for finding in findings:

            if trace:
                ev = finding.evidence or {}
                detector = ev.get("detector") or f"testing_agent.{finding.type.value}"
                trace.log_raw_observation(
                    finding,
                    detector=detector,
                    reason=ev.get("creation_reason", "detector emitted finding"),
                )

            emit_scan_event(

                "issue_found",

                f"Issue found: {finding.title}",

                {"finding": finding.to_dict()},

            )

            if state and finding.id not in {f.get("id") for f in state.findings}:

                state.findings.append(finding.to_dict())

        enqueue_ai_review(scan_id, findings)
