"""Phase 2 live scan orchestration with event streaming."""

from __future__ import annotations

import threading
from typing import List, Optional

from ..logging_config import get_logger
from ..models import Report, RunMode, RunStatus
from .event_bus import reset_active_bus, scan_registry, set_active_bus

logger = get_logger(__name__)


class ScanService:
    """Wraps QAOrchestrator with live event emission and workspace state."""

    def __init__(self, orchestrator) -> None:
        self._orchestrator = orchestrator

    def start_scan(
        self,
        mode: str,
        target: str,
        special_tests: Optional[list] = None,
        *,
        custom_instructions: str = "",
        viewport_mode: str = "desktop",
        headed: Optional[bool] = None,
        pr_metadata: Optional[dict] = None,
    ) -> tuple[str, str]:
        """Create pending report + scan state; return (scan_id, report_id)."""
        run_mode = RunMode.URL if mode == "url" else RunMode.GITHUB
        report = self._orchestrator.create_pending(run_mode, target)
        report.special_tests = special_tests or []
        report.custom_instructions = custom_instructions
        report.viewport_mode = viewport_mode
        report.headed = headed
        report.pr_metadata = pr_metadata or {}
        self._orchestrator._store.save(report.to_dict())
        scan_id = report.report_id
        bus, _state = scan_registry.create(scan_id, report.report_id, mode, target)
        bus.emit(
            "scan_started",
            f"Scan started for {target}",
            {
                "mode": mode,
                "target": target,
                "headed": headed,
                "viewport_mode": viewport_mode,
                "has_journey": bool(custom_instructions or special_tests),
            },
        )
        return scan_id, report.report_id

    def run_scan_async(
        self,
        scan_id: str,
        mode: str,
        target: str,
        special_tests: Optional[list] = None,
        *,
        custom_instructions: str = "",
        viewport_mode: str = "desktop",
        headed: Optional[bool] = None,
    ) -> None:
        """Execute scan in a background thread."""
        thread = threading.Thread(
            target=self._run_scan,
            args=(scan_id, mode, target, special_tests or []),
            kwargs={
                "custom_instructions": custom_instructions,
                "viewport_mode": viewport_mode,
                "headed": headed,
            },
            daemon=True,
            name=f"scan-{scan_id}",
        )
        thread.start()

    def _run_scan(
        self,
        scan_id: str,
        mode: str,
        target: str,
        special_tests: list,
        *,
        custom_instructions: str = "",
        viewport_mode: str = "desktop",
        headed: Optional[bool] = None,
    ) -> None:
        bus = scan_registry.get_bus(scan_id)
        state = scan_registry.get_state(scan_id)
        if bus is None or state is None:
            return

        token = set_active_bus(bus)
        state.status = "running"
        try:
            stored = self._orchestrator._store.get(scan_id) or {}
            pending = Report(
                report_id=scan_id,
                mode=RunMode.URL if mode == "url" else RunMode.GITHUB,
                target=target,
                status=RunStatus.PENDING,
                special_tests=special_tests,
                custom_instructions=custom_instructions or stored.get("custom_instructions", ""),
                viewport_mode=viewport_mode or stored.get("viewport_mode", "desktop"),
                headed=headed if headed is not None else stored.get("headed"),
                pr_metadata=stored.get("pr_metadata") or {},
            )
            if mode == "url":
                self._orchestrator.run_url(
                    target,
                    pending,
                    special_tests=special_tests,
                )
            else:
                self._orchestrator.run_github(target, pending)

            saved = self._orchestrator._store.get(scan_id)
            if saved:
                state.status = saved.get("status", "completed")
                state.findings = saved.get("findings", state.findings)
                saved_progress = saved.get("progress") or {}
                if isinstance(saved_progress, dict):
                    for key, value in saved_progress.items():
                        if hasattr(state.progress, key):
                            setattr(state.progress, key, value)
                if state.status in ("completed", "failed", "complete"):
                    state.progress.reporting = "completed"
                state.ai_review = saved.get("ai_review", state.ai_review)
                state.raw_observation_count = saved.get(
                    "raw_observation_count", state.raw_observation_count
                )
                state.suppressed_duplicate_count = saved.get(
                    "suppressed_duplicate_count", state.suppressed_duplicate_count
                )
                state.normalized_finding_count = saved.get(
                    "normalized_finding_count", state.normalized_finding_count
                )
            else:
                state.status = "completed"
        except Exception as exc:  # noqa: BLE001
            logger.exception("Scan %s failed", scan_id)
            state.status = "failed"
            state.error = str(exc)
        finally:
            reset_active_bus(token)
