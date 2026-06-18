"""Tests for optional AI verification layer (Ollama)."""

import json
import sys
from dataclasses import replace

from backend.config import AI_CONFIG
from backend.models import Finding, FindingType, Report, RunMode, RunStatus, Severity
from backend.services import ai_verifier
from backend.services.ai_verifier import (
    AIReviewResult,
    build_llm_input,
    check_ollama_health,
    compact_finding_for_ai,
    parse_ollama_response,
    validate_llm_response,
    verify_findings,
)


def _finding(**kwargs) -> Finding:
    defaults = {
        "type": FindingType.ACCESSIBILITY,
        "severity": Severity.HIGH,
        "title": "Test issue",
        "description": "desc",
    }
    defaults.update(kwargs)
    return Finding(**defaults)


def _mock_tags_response(models):
    class FakeResp:
        status_code = 200

        def json(self):
            return {"models": [{"name": m} for m in models]}

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def get(self, url):
            return FakeResp()

    return FakeClient


def test_ai_disabled_by_default():
    findings = [_finding()]
    updated, review = verify_findings(findings)
    assert review.status == "skipped"
    assert review.enabled is False
    assert updated[0].ai_verdict is None


def test_ai_disabled_emits_skipped_event(monkeypatch):
    events = []
    monkeypatch.setattr(ai_verifier, "emit_scan_event", lambda *a, **k: events.append(a[0]))
    verify_findings([_finding()])
    assert "ai_review_skipped" in events


def test_ollama_health_ok(monkeypatch):
    monkeypatch.setitem(
        sys.modules,
        "httpx",
        type("M", (), {"Client": _mock_tags_response(["qwen2.5-coder:7b"]), "TimeoutException": TimeoutError}),
    )
    health = check_ollama_health(replace(AI_CONFIG, model="qwen2.5-coder:7b"))
    assert health["available"] is True
    assert health["status"] == "ok"


def test_ollama_model_missing(monkeypatch):
    monkeypatch.setitem(
        sys.modules,
        "httpx",
        type("M", (), {"Client": _mock_tags_response(["llama3:8b"]), "TimeoutException": TimeoutError}),
    )
    health = check_ollama_health(replace(AI_CONFIG, model="qwen2.5-coder:7b"))
    assert health["available"] is False
    assert health["status"] == "model_missing"
    assert "ollama pull" in health["message"]


def test_ollama_unavailable_when_enabled(monkeypatch):
    monkeypatch.setattr(ai_verifier, "AI_CONFIG", replace(AI_CONFIG, enabled=True))
    monkeypatch.setattr(ai_verifier, "check_ollama_health", lambda cfg=None: {"available": False, "status": "unavailable", "message": "down", "models": []})
    events = []
    monkeypatch.setattr(ai_verifier, "emit_scan_event", lambda *a, **k: events.append(a[0]))

    findings = [_finding(type=FindingType.CONSOLE, title="Error", description="bootstrap failed")]
    updated, review = verify_findings(findings)
    assert review.status == "unavailable"
    assert review.findings_reviewed == 0
    assert updated[0].ai_verdict is None
    assert "ai_review_unavailable" in events
    assert "ai_health_check" in events


def test_model_missing_skips_review(monkeypatch):
    monkeypatch.setattr(ai_verifier, "AI_CONFIG", replace(AI_CONFIG, enabled=True))
    monkeypatch.setattr(
        ai_verifier,
        "check_ollama_health",
        lambda cfg=None: {
            "available": False,
            "status": "model_missing",
            "message": "Run: ollama pull qwen2.5-coder:7b",
            "models": ["llama3:8b"],
        },
    )
    events = []
    monkeypatch.setattr(ai_verifier, "emit_scan_event", lambda *a, **k: events.append(a[0]))

    _, review = verify_findings([_finding()])
    assert review.status == "model_missing"
    assert review.findings_reviewed == 0
    assert "ai_model_missing" in events


def test_valid_ollama_json_populates_fields(monkeypatch):
    monkeypatch.setattr(ai_verifier, "AI_CONFIG", replace(AI_CONFIG, enabled=True, max_findings=25))
    monkeypatch.setattr(
        ai_verifier,
        "check_ollama_health",
        lambda cfg=None: {"available": True, "status": "ok", "message": "ok", "models": [AI_CONFIG.model]},
    )

    fid = "abc123finding1"

    def fake_call(prompt):
        return (
            f'{{"finding_id":"{fid}","verdict":"real","confidence":0.91,'
            f'"reason":"Clear accessibility defect.","improved_fix":"Add alt text."}}'
        )

    monkeypatch.setattr(ai_verifier, "_call_ollama", fake_call)
    finding = _finding(id=fid, title="Image missing alt text")
    updated, review = verify_findings([finding])

    assert review.status == "completed"
    assert review.findings_reviewed == 1
    assert review.success_count == 1
    assert review.real == 1
    assert updated[0].ai_verdict == "real"
    assert updated[0].ai_status == "reviewed"
    assert updated[0].ai_confidence == 0.91
    assert updated[0].ai_reason == "Clear accessibility defect."
    assert updated[0].improved_fix == "Add alt text."


def test_ollama_outer_response_parsed(monkeypatch):
    monkeypatch.setattr(ai_verifier, "AI_CONFIG", replace(AI_CONFIG, enabled=True))
    monkeypatch.setattr(
        ai_verifier,
        "check_ollama_health",
        lambda cfg=None: {"available": True, "status": "ok", "message": "ok", "models": [AI_CONFIG.model]},
    )
    fid = "abc123finding1"
    inner = json.dumps(
        {
            "finding_id": fid,
            "verdict": "real",
            "confidence": 0.9,
            "reason": "Confirmed bug.",
            "improved_fix": "Fix it.",
        }
    )
    outer = json.dumps({"response": inner, "done": True})

    monkeypatch.setattr(ai_verifier, "_call_ollama", lambda prompt: outer)
    updated, review = verify_findings([_finding(id=fid)])
    assert review.status == "completed"
    assert updated[0].ai_verdict == "real"
    assert updated[0].ai_status == "reviewed"


def test_blank_response_marks_failed(monkeypatch):
    monkeypatch.setattr(ai_verifier, "AI_CONFIG", replace(AI_CONFIG, enabled=True))
    monkeypatch.setattr(
        ai_verifier,
        "check_ollama_health",
        lambda cfg=None: {"available": True, "status": "ok", "message": "ok", "models": [AI_CONFIG.model]},
    )
    monkeypatch.setattr(ai_verifier, "_call_ollama", lambda prompt: "")

    finding = _finding(id="find-blank01")
    updated, review = verify_findings([finding])
    assert review.status == "failed"
    assert updated[0].ai_status == "failed"
    assert updated[0].ai_verdict == "uncertain"
    assert "blank" in (updated[0].ai_reason or "").lower()


def test_invalid_ollama_json_safe_fallback(monkeypatch):
    monkeypatch.setattr(ai_verifier, "AI_CONFIG", replace(AI_CONFIG, enabled=True))
    monkeypatch.setattr(
        ai_verifier,
        "check_ollama_health",
        lambda cfg=None: {"available": True, "status": "ok", "message": "ok", "models": [AI_CONFIG.model]},
    )
    monkeypatch.setattr(ai_verifier, "_call_ollama", lambda prompt: "not json at all")

    finding = _finding(id="find-invalid1")
    updated, review = verify_findings([finding])
    assert review.status == "failed"
    assert updated[0].ai_verdict == "uncertain"
    assert updated[0].ai_status == "failed"
    assert "invalid" in (updated[0].ai_reason or "").lower()


def test_mixed_success_partial_status(monkeypatch):
    monkeypatch.setattr(ai_verifier, "AI_CONFIG", replace(AI_CONFIG, enabled=True, max_findings=25))
    monkeypatch.setattr(
        ai_verifier,
        "check_ollama_health",
        lambda cfg=None: {"available": True, "status": "ok", "message": "ok", "models": [AI_CONFIG.model]},
    )

    def fake_call(prompt):
        if "good" in prompt:
            return '{"finding_id":"goodfind0001","verdict":"real","confidence":0.9,"reason":"ok","improved_fix":null}'
        return ""

    monkeypatch.setattr(ai_verifier, "_call_ollama", fake_call)
    events = []
    monkeypatch.setattr(ai_verifier, "emit_scan_event", lambda *a, **k: events.append(a[0]))

    findings = [
        _finding(id="goodfind0001", title="good issue"),
        _finding(id="badfind00001", title="bad issue"),
    ]
    _, review = verify_findings(findings)
    assert review.status == "partial"
    assert review.success_count == 1
    assert review.findings_reviewed == 2
    assert "ai_review_partial" in events


def test_hallucinated_finding_id_rejected():
    raw = (
        '{"finding_id":"wrong-id","verdict":"real","confidence":0.9,'
        '"reason":"Real issue","improved_fix":"fix"}'
    )
    result = validate_llm_response(raw, "expected-id")
    assert result["verdict"] == "uncertain"
    assert result["confidence"] == 0.0


def test_invalid_verdict_rejected():
    raw = '{"finding_id":"x","verdict":"maybe","confidence":0.5,"reason":"unclear"}'
    result = validate_llm_response(raw, "x")
    assert result["verdict"] == "uncertain"
    assert result["confidence"] == 0.0


def test_parse_ollama_response_code_fence():
    raw = 'Here is the result:\n```json\n{"finding_id":"x","verdict":"real","confidence":0.8,"reason":"ok","improved_fix":null}\n```'
    parsed = parse_ollama_response(raw, "x")
    assert parsed["verdict"] == "real"


def test_max_findings_respected(monkeypatch):
    monkeypatch.setattr(
        ai_verifier,
        "AI_CONFIG",
        replace(AI_CONFIG, enabled=True, max_findings=3),
    )
    monkeypatch.setattr(
        ai_verifier,
        "check_ollama_health",
        lambda cfg=None: {"available": True, "status": "ok", "message": "ok", "models": [AI_CONFIG.model]},
    )

    calls = []

    def fake_verify(finding):
        calls.append(finding.id)
        return (
            {
                "finding_id": finding.id,
                "verdict": "uncertain",
                "confidence": 0.5,
                "reason": "ok",
                "improved_fix": None,
            },
            True,
        )

    monkeypatch.setattr(ai_verifier, "_verify_one", fake_verify)
    findings = [_finding(id=f"f{i}") for i in range(10)]
    _, review = verify_findings(findings)
    assert review.findings_reviewed == 3
    assert len(calls) == 3


def test_event_emission_during_review(monkeypatch):
    monkeypatch.setattr(ai_verifier, "AI_CONFIG", replace(AI_CONFIG, enabled=True, max_findings=5))
    monkeypatch.setattr(
        ai_verifier,
        "check_ollama_health",
        lambda cfg=None: {"available": True, "status": "ok", "message": "ok", "models": [AI_CONFIG.model]},
    )
    monkeypatch.setattr(
        ai_verifier,
        "_verify_one",
        lambda f: (
            {
                "finding_id": f.id,
                "verdict": "real",
                "confidence": 0.8,
                "reason": "ok",
                "improved_fix": None,
            },
            True,
        ),
    )
    events = []
    monkeypatch.setattr(ai_verifier, "emit_scan_event", lambda *a, **k: events.append(a[0]))

    verify_findings([_finding(id="evt1")])
    assert "ai_health_check" in events
    assert "ai_review_started" in events
    assert "ai_finding_review_started" in events
    assert "ai_finding_review_completed" in events
    assert "ai_review_completed" in events


def test_compact_finding_excludes_massive_fields():
    finding = _finding(
        evidence={
            "elementBoxes": [{"x": 1, "y": 2}] * 100,
            "pages": ["http://a", "http://b"],
            "network": [{"url": "http://x"}] * 50,
            "html": "<img>",
            "selector": "img",
            "dom_context": "header img",
        }
    )
    compact = compact_finding_for_ai(finding)
    serialized = json.dumps(compact)
    assert "elementBoxes" not in serialized
    assert "pages" not in serialized
    assert "network" not in serialized or compact["evidence"].get("network") is None
    assert "html" in compact["evidence"]


def test_report_serialization_includes_ai_fields():
    finding = _finding(
        id="rep1",
        ai_verdict="real",
        ai_confidence=0.88,
        ai_reason="Confirmed",
        ai_status="reviewed",
        improved_fix="Fix it",
    )
    report = Report(
        report_id="r1",
        mode=RunMode.URL,
        target="http://x",
        status=RunStatus.COMPLETED,
        findings=[finding],
        ai_review=AIReviewResult(
            enabled=True,
            status="completed",
            findings_reviewed=1,
            success_count=1,
            real=1,
        ).to_dict(),
    )
    data = report.to_dict()
    assert data["findings"][0]["ai_verdict"] == "real"
    assert data["findings"][0]["ai_status"] == "reviewed"
    assert data["ai_review"]["status"] == "completed"
    assert data["summary"]["ai_review"]["findings_reviewed"] == 1


def test_build_llm_input_redacts_secrets():
    finding = _finding(
        type=FindingType.STATIC_CODE,
        title="Hardcoded secret",
        description="Found sk_live_7Hx9mK2pQw4nRt8vL6sY3uZ in api.ts",
        evidence={"value": "sk_live_7Hx9mK2pQw4nRt8vL6sY3uZ"},
    )
    payload = build_llm_input(finding)
    serialized = str(payload)
    assert "sk_live_7Hx9mK2pQw4nRt8vL6sY3uZ" not in serialized
    assert "..." in serialized


def test_html_report_renders_ai_badge():
    from backend.services.report_generator import ReportGenerator

    finding = _finding(
        ai_verdict="real",
        ai_confidence=0.9,
        ai_reason="Verified missing alt.",
        ai_status="reviewed",
        improved_fix="Add descriptive alt.",
        suggested_fix="Add alt.",
        root_cause="No alt attribute.",
    )
    report = Report(
        report_id="html-ai",
        mode=RunMode.URL,
        target="http://x",
        status=RunStatus.COMPLETED,
        findings=[finding],
        ai_review={"enabled": True, "status": "completed", "findings_reviewed": 1, "real": 1},
    )
    html_path = ReportGenerator().generate_html(report)
    html = html_path.read_text(encoding="utf-8")
    assert "Verified real" in html
    assert "AI-improved fix" in html


def test_html_report_shows_unavailable_banner():
    from backend.services.report_generator import ReportGenerator

    report = Report(
        report_id="html-ai-unavail",
        mode=RunMode.URL,
        target="http://x",
        status=RunStatus.COMPLETED,
        findings=[_finding()],
        ai_review={
            "enabled": True,
            "status": "unavailable",
            "error": "Ollama not reachable",
            "findings_reviewed": 0,
        },
    )
    html_path = ReportGenerator().generate_html(report)
    html = html_path.read_text(encoding="utf-8")
    assert "AI review unavailable" in html
