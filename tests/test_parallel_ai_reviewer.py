"""Tests for parallel AI review coordinator."""

from unittest.mock import patch

from backend.models import Finding, FindingType, Severity
from backend.services.parallel_ai_reviewer import (
    ParallelAIReviewer,
    finish_parallel_ai,
    start_parallel_ai,
)


def _finding(fid: str = "f1") -> Finding:
    return Finding(
        id=fid,
        type=FindingType.NETWORK,
        severity=Severity.MEDIUM,
        title="Broken asset",
        description="404 on image",
    )


def test_finish_falls_back_when_parallel_not_started():
    findings = [_finding()]
    updated, review = finish_parallel_ai("scan-missing", findings)
    assert review.status == "skipped"
    assert updated[0].ai_verdict is None


@patch("backend.services.parallel_ai_reviewer.check_ollama_health")
def test_parallel_reviews_during_enqueue(mock_health):
    mock_health.return_value = {
        "available": True,
        "status": "ok",
        "message": "ok",
        "models": ["qwen2.5-coder:7b"],
    }

    with patch("backend.services.parallel_ai_reviewer.AI_CONFIG") as cfg:
        cfg.enabled = True
        cfg.provider = "ollama"
        cfg.model = "qwen2.5-coder:7b"
        cfg.max_findings = 5
        cfg.worker_count = 2
        cfg.timeout_seconds = 5

        with patch("backend.services.parallel_ai_reviewer._verify_one") as mock_verify:
            mock_verify.return_value = (
                {
                    "finding_id": "f1",
                    "verdict": "real",
                    "confidence": 0.9,
                    "reason": "clear 404",
                    "improved_fix": None,
                },
                True,
            )
            reviewer = start_parallel_ai("scan-1")
            assert reviewer is not None
            reviewer.enqueue([_finding()])
            updated, review = reviewer.finish([_finding()])
            assert review.findings_reviewed == 1
            assert review.real == 1
            assert updated[0].ai_verdict == "real"
