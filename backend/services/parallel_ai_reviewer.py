"""Run AI finding review in parallel with deterministic QA passes."""

from __future__ import annotations

import threading
from concurrent.futures import Future, ThreadPoolExecutor, wait
from typing import Dict, List, Optional, Set, Tuple

from ..config import AI_CONFIG, QC_CONFIG
from ..logging_config import get_logger
from ..models import Finding, PageCapture
from .ai_verifier import (
    AIReviewResult,
    _apply_annotation,
    _compute_review_status,
    _emit_review_finished,
    _verify_one,
    check_ollama_health,
)
from .event_bus import EventBus, emit_scan_event, reset_active_bus, scan_registry, set_active_bus
from .timed_task import run_timed_task

logger = get_logger(__name__)

_ACTIVE: Dict[str, "ParallelAIReviewer"] = {}
_REGISTRY_LOCK = threading.Lock()


def _worker_count() -> int:
    return max(1, AI_CONFIG.worker_count)


class ParallelAIReviewer:
    """Review findings on a background pool while the scan continues."""

    def __init__(self, scan_id: str, bus: Optional[EventBus]) -> None:
        self.scan_id = scan_id
        self._bus = bus
        self._lock = threading.Lock()
        self._review = AIReviewResult(
            enabled=True,
            provider=AI_CONFIG.provider,
            model=AI_CONFIG.model,
        )
        self._annotations: Dict[str, Tuple[Dict, bool]] = {}
        self._reviewed_ids: Set[str] = set()
        self._queued_ids: Set[str] = set()
        self._futures: List[Future] = []
        self._executor = ThreadPoolExecutor(
            max_workers=_worker_count(),
            thread_name_prefix=f"ai-{scan_id[:8]}",
        )
        self._started = False
        self._total_target = AI_CONFIG.max_findings

    def enqueue(self, findings: List[Finding]) -> None:
        if not self._started:
            return
        for finding in findings:
            with self._lock:
                if len(self._queued_ids) >= self._total_target:
                    break
                if finding.id in self._queued_ids:
                    continue
                self._queued_ids.add(finding.id)
                index = len(self._queued_ids)
            self._futures.append(self._executor.submit(self._review_one, finding, index))

    def finish(
        self,
        findings: List[Finding],
        pages: Optional[List[PageCapture]] = None,
    ) -> Tuple[List[Finding], AIReviewResult]:
        _ = pages
        if self._started:
            remaining = [
                f
                for f in findings
                if f.id not in self._queued_ids and len(self._queued_ids) < self._total_target
            ]
            self.enqueue(remaining)

        if self._futures:
            wait(self._futures)

        self._executor.shutdown(wait=False)
        self._apply_to_findings(findings)

        if not self._started:
            self._review.status = "skipped"
            return findings, self._review

        self._review.status = _compute_review_status(
            self._review.success_count,
            self._review.findings_reviewed,
        )
        _emit_review_finished(self._review)
        return findings, self._review

    def _review_one(self, finding: Finding, index: int) -> None:
        token = set_active_bus(self._bus) if self._bus else None
        total = self._total_target
        try:
            emit_scan_event(
                "ai_finding_review_started",
                f"Reviewing finding {index}/{total}: {finding.title}",
                {
                    "finding_id": finding.id,
                    "title": finding.title,
                    "index": index,
                    "total": total,
                    "parallel": True,
                },
            )
            review_timeout = min(AI_CONFIG.timeout_seconds, float(QC_CONFIG.pass_timeout_seconds))
            timed = run_timed_task(
                f"ai_review:{finding.id[:8]}",
                lambda: _verify_one(finding),
                bus=self._bus,
                timeout_sec=review_timeout,
            )
            if timed is None:
                annotation = {
                    "finding_id": finding.id,
                    "verdict": "uncertain",
                    "confidence": 0.0,
                    "reason": f"AI review timed out after {int(review_timeout)}s",
                    "improved_fix": None,
                }
                success = False
            else:
                annotation, success = timed

            with self._lock:
                self._annotations[finding.id] = (annotation, success)
                self._reviewed_ids.add(finding.id)
                self._review.findings_reviewed += 1
                if success:
                    self._review.success_count += 1
                verdict = annotation.get("verdict", "uncertain")
                if verdict == "real":
                    self._review.real += 1
                elif verdict == "likely_false_positive":
                    self._review.likely_false_positives += 1
                else:
                    self._review.uncertain += 1

            if success:
                emit_scan_event(
                    "ai_finding_review_completed",
                    f"AI reviewed {index}/{total}: {finding.title} → {verdict}",
                    {
                        "finding_id": finding.id,
                        "verdict": verdict,
                        "confidence": annotation.get("confidence"),
                        "index": index,
                        "total": total,
                        "parallel": True,
                    },
                )
            else:
                emit_scan_event(
                    "ai_finding_review_failed",
                    f"AI review failed {index}/{total}: {finding.title}",
                    {
                        "finding_id": finding.id,
                        "reason": annotation.get("reason"),
                        "index": index,
                        "total": total,
                        "parallel": True,
                    },
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Parallel AI review failed for %s: %s", finding.id, exc)
        finally:
            if token is not None:
                reset_active_bus(token)

    def _apply_to_findings(self, findings: List[Finding]) -> None:
        for finding in findings:
            payload = self._resolve_annotation(finding)
            if payload:
                annotation, success = payload
                _apply_annotation(finding, annotation, success=success)

    def _resolve_annotation(self, finding: Finding) -> Optional[Tuple[Dict, bool]]:
        with self._lock:
            if finding.id in self._annotations:
                return self._annotations[finding.id]
            for related_id in finding.related_findings or []:
                if related_id in self._annotations:
                    return self._annotations[related_id]
        return None


def start_parallel_ai(scan_id: str) -> Optional[ParallelAIReviewer]:
    """Start background AI reviewers for a scan; returns None when AI is off/unavailable."""
    if not AI_CONFIG.enabled or AI_CONFIG.provider != "ollama":
        emit_scan_event(
            "ai_review_skipped",
            "AI verification disabled",
            {"status": "skipped", "enabled": AI_CONFIG.enabled},
        )
        return None

    health = check_ollama_health(AI_CONFIG)
    emit_scan_event(
        "ai_health_check",
        health["message"],
        {"status": health["status"], "models": health.get("models", [])},
    )

    if health["status"] == "model_missing":
        emit_scan_event("ai_model_missing", health["message"], health)
        return None
    if not health["available"]:
        emit_scan_event("ai_review_unavailable", f"AI review unavailable: {health['message']}", health)
        return None

    bus = scan_registry.get_bus(scan_id)
    reviewer = ParallelAIReviewer(scan_id, bus)
    reviewer._started = True
    emit_scan_event(
        "ai_review_started",
        f"AI review running in parallel (up to {AI_CONFIG.max_findings} findings, "
        f"{_worker_count()} workers)",
        {"model": AI_CONFIG.model, "count": AI_CONFIG.max_findings, "parallel": True},
    )

    with _REGISTRY_LOCK:
        _ACTIVE[scan_id] = reviewer
    return reviewer


def get_parallel_ai(scan_id: str) -> Optional[ParallelAIReviewer]:
    with _REGISTRY_LOCK:
        return _ACTIVE.get(scan_id)


def enqueue_ai_review(scan_id: str, findings: List[Finding]) -> None:
    reviewer = get_parallel_ai(scan_id)
    if reviewer and findings:
        reviewer.enqueue(findings)


def finish_parallel_ai(
    scan_id: str,
    findings: List[Finding],
    pages: Optional[List[PageCapture]] = None,
) -> Tuple[List[Finding], AIReviewResult]:
    """Drain parallel reviewers or fall back to sequential verify_findings."""
    with _REGISTRY_LOCK:
        reviewer = _ACTIVE.pop(scan_id, None)

    if reviewer is None:
        from .ai_verifier import verify_findings

        return verify_findings(findings, pages=pages)

    already_done = reviewer._review.findings_reviewed > 0 or bool(reviewer._futures)
    if already_done:
        emit_scan_event(
            "reporting_ai_review",
            "Waiting for in-flight AI reviews to finish",
            {"count": len(findings), "parallel": True},
        )
    return reviewer.finish(findings, pages=pages)
