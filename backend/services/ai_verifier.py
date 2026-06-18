"""Optional local LLM verification via Ollama (disabled by default).

The verifier annotates normalized findings only — it never creates or deletes
findings. The deterministic QA engine remains the source of truth.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple, Union

from ..config import AIConfig, AI_CONFIG
from ..logging_config import get_logger
from ..models import Finding, PageCapture
from .event_bus import emit_scan_event

logger = get_logger(__name__)

SYSTEM_PROMPT = (
    "You are a QA verification function.\n"
    "Return ONLY valid JSON.\n"
    "No markdown.\n"
    "No prose.\n"
    "No code fences.\n\n"
    "Allowed verdicts:\n"
    "real\n"
    "likely_false_positive\n"
    "uncertain\n\n"
    "Schema:\n"
    "{\n"
    '  "finding_id": "same id as input",\n'
    '  "verdict": "real",\n'
    '  "confidence": 0.0,\n'
    '  "reason": "brief reason",\n'
    '  "improved_fix": "brief fix or null"\n'
    "}\n\n"
    "Rules:\n"
    "- Do not invent findings.\n"
    "- Do not change finding_id.\n"
    "- Use only the evidence.\n"
    "- If evidence objectively proves a bug, verdict = real.\n"
    "- If evidence suggests normal layout/intentional behavior, verdict = likely_false_positive.\n"
    "- If evidence is insufficient, verdict = uncertain."
)

_VALID_VERDICTS = frozenset({"real", "likely_false_positive", "uncertain"})
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)
_SECRET_VALUE_RE = re.compile(
    r"(sk_[a-zA-Z0-9_]{8,})|"
    r"((?:api[_-]?key|client[_-]?secret|password|token|secret)\s*[:=]\s*['\"]?)([^'\"\s]{6,})",
    re.IGNORECASE,
)
_MAX_HTML_CHARS = 500
_MAX_PROMPT_CHARS = 8000

_EXCLUDED_EVIDENCE_KEYS = frozenset(
    {
        "elementBoxes",
        "element_boxes",
        "pages",
        "network",
        "network_requests",
        "requests",
        "all_requests",
        "screenshot_base64",
        "base64",
        "full_html",
        "page_html",
        "dom_tree",
        "ai_verdict",
        "ai_confidence",
        "ai_reason",
        "improved_fix",
        "ai_status",
    }
)

INVALID_ANNOTATION: Dict[str, Any] = {
    "verdict": "uncertain",
    "confidence": 0.0,
    "reason": "AI output invalid; ignored safely.",
    "improved_fix": None,
}


@dataclass
class AIReviewResult:
    """Aggregate metadata for an AI review pass."""

    enabled: bool = False
    provider: str = "ollama"
    model: str = ""
    status: str = "skipped"  # skipped | unavailable | model_missing | completed | partial | failed
    findings_reviewed: int = 0
    success_count: int = 0
    likely_false_positives: int = 0
    uncertain: int = 0
    real: int = 0
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        data = {
            "enabled": self.enabled,
            "provider": self.provider,
            "model": self.model,
            "status": self.status,
            "findings_reviewed": self.findings_reviewed,
            "success_count": self.success_count,
            "likely_false_positives": self.likely_false_positives,
            "uncertain": self.uncertain,
            "real": self.real,
        }
        if self.error:
            data["error"] = self.error
        return data


def check_ollama_health(config: Optional[AIConfig] = None) -> Dict[str, Any]:
    """Check Ollama availability and whether the configured model is installed."""
    cfg = config or AI_CONFIG
    base_url = cfg.ollama_url.rstrip("/")
    result: Dict[str, Any] = {
        "available": False,
        "status": "unavailable",
        "message": "Ollama not reachable",
        "models": [],
    }

    try:
        import httpx  # type: ignore
    except Exception as exc:  # pragma: no cover
        result["message"] = f"httpx unavailable: {exc}"
        return result

    tags_url = f"{base_url}/api/tags"
    timeout = min(cfg.timeout_seconds, 10.0)
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.get(tags_url)
            if resp.status_code != 200:
                result["message"] = f"Ollama /api/tags returned HTTP {resp.status_code}"
                result["status"] = "invalid_response"
                return result

            data = resp.json()
            models = [m.get("name", "") for m in data.get("models", []) if m.get("name")]
            result["models"] = models

            if not _model_installed(cfg.model, models):
                result["status"] = "model_missing"
                result["message"] = f"Model '{cfg.model}' not installed. Run: ollama pull {cfg.model}"
                return result

            result["available"] = True
            result["status"] = "ok"
            result["message"] = "Ollama reachable and model installed"
            return result
    except httpx.TimeoutException:
        result["status"] = "timeout"
        result["message"] = f"Ollama health check timed out after {timeout}s"
        return result
    except Exception as exc:  # noqa: BLE001
        result["message"] = f"Ollama health check failed: {exc}"
        return result


def verify_findings(
    findings: List[Finding],
    pages: Optional[List[PageCapture]] = None,
) -> Tuple[List[Finding], AIReviewResult]:
    """Annotate normalized findings when AI is enabled; never mutate finding count."""
    _ = pages  # reserved for future page-metric enrichment
    review = AIReviewResult(
        enabled=AI_CONFIG.enabled,
        provider=AI_CONFIG.provider,
        model=AI_CONFIG.model,
    )

    if not AI_CONFIG.enabled or AI_CONFIG.provider != "ollama":
        review.status = "skipped"
        emit_scan_event(
            "ai_review_skipped",
            "AI verification disabled",
            {"status": "skipped", "enabled": AI_CONFIG.enabled},
        )
        return findings, review

    health = check_ollama_health(AI_CONFIG)
    emit_scan_event(
        "ai_health_check",
        health["message"],
        {"status": health["status"], "models": health.get("models", [])},
    )

    if health["status"] == "model_missing":
        review.status = "model_missing"
        review.error = health["message"]
        emit_scan_event("ai_model_missing", health["message"], health)
        return findings, review

    if not health["available"]:
        review.status = "unavailable"
        review.error = health["message"]
        emit_scan_event("ai_review_unavailable", f"AI review unavailable: {health['message']}", health)
        return findings, review

    to_review = findings[: AI_CONFIG.max_findings]
    total = len(to_review)
    emit_scan_event(
        "ai_review_started",
        f"AI review started for {total} findings",
        {"model": AI_CONFIG.model, "count": total},
    )

    from ..config import QC_CONFIG
    from .timed_task import run_timed_task

    review_timeout = min(AI_CONFIG.timeout_seconds, float(QC_CONFIG.pass_timeout_seconds))

    try:
        for idx, finding in enumerate(to_review, start=1):
            emit_scan_event(
                "ai_finding_review_started",
                f"Reviewing finding {idx}/{total}: {finding.title}",
                {"finding_id": finding.id, "title": finding.title, "index": idx, "total": total},
            )
            timed = run_timed_task(
                f"ai_review:{finding.id[:8]}",
                lambda f=finding: _verify_one(f),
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
            _apply_annotation(finding, annotation, success=success)
            review.findings_reviewed += 1
            if success:
                review.success_count += 1

            verdict = annotation.get("verdict", "uncertain")
            if verdict == "real":
                review.real += 1
            elif verdict == "likely_false_positive":
                review.likely_false_positives += 1
            else:
                review.uncertain += 1

            if success:
                emit_scan_event(
                    "ai_finding_review_completed",
                    f"AI reviewed {idx}/{total}: {finding.title} → {verdict}",
                    {
                        "finding_id": finding.id,
                        "verdict": verdict,
                        "confidence": annotation.get("confidence"),
                        "index": idx,
                        "total": total,
                    },
                )
            else:
                emit_scan_event(
                    "ai_finding_review_failed",
                    f"AI review failed {idx}/{total}: {finding.title}",
                    {
                        "finding_id": finding.id,
                        "reason": annotation.get("reason"),
                        "index": idx,
                        "total": total,
                    },
                )

        review.status = _compute_review_status(review.success_count, review.findings_reviewed)
        _emit_review_finished(review)
    except Exception as exc:  # noqa: BLE001
        logger.warning("AI review failed: %s", exc)
        review.status = "failed"
        review.error = str(exc)
        emit_scan_event("ai_review_failed", f"AI review failed: {exc}", {"error": str(exc)})

    return findings, review


def _compute_review_status(success_count: int, total_reviewed: int) -> str:
    if total_reviewed == 0:
        return "failed"
    if success_count == 0:
        return "failed"
    if success_count < total_reviewed:
        return "partial"
    return "completed"


def _emit_review_finished(review: AIReviewResult) -> None:
    payload = review.to_dict()
    msg = (
        f"AI review {review.status} — {review.real} real, "
        f"{review.likely_false_positives} likely false positives, "
        f"{review.uncertain} uncertain ({review.success_count}/{review.findings_reviewed} succeeded)"
    )
    if review.status == "completed":
        emit_scan_event("ai_review_completed", msg, payload)
    elif review.status == "partial":
        emit_scan_event("ai_review_partial", msg, payload)
    else:
        emit_scan_event("ai_review_failed", msg, payload)


def _verify_one(finding: Finding) -> Tuple[Dict[str, Any], bool]:
    llm_input = compact_finding_for_ai(finding)
    prompt = _build_prompt(llm_input)
    raw = _call_ollama(prompt)
    parsed = parse_ollama_response(raw, finding.id)
    if parsed.get("_parse_failed"):
        return (
            {
                "finding_id": finding.id,
                "verdict": "uncertain",
                "confidence": 0.0,
                "reason": parsed.get("reason", "Ollama returned invalid response."),
                "improved_fix": None,
            },
            False,
        )
    validated = validate_llm_dict(parsed, finding.id)
    if validated.get("_validation_failed"):
        return (
            {
                "finding_id": finding.id,
                "verdict": "uncertain",
                "confidence": 0.0,
                "reason": validated.get("reason", INVALID_ANNOTATION["reason"]),
                "improved_fix": None,
            },
            False,
        )
    return validated, True


def compact_finding_for_ai(finding: Finding) -> Dict[str, Any]:
    """Return a compact finding payload suitable for LLM verification."""
    raw = finding.evidence or {}
    evidence = _compact_evidence(finding, raw)

    data: Dict[str, Any] = {
        "id": finding.id,
        "type": finding.type.value,
        "title": _redact_text(finding.title),
        "description": _redact_text(finding.description[:800]),
        "selector": finding.selector,
        "page_url": finding.page_url,
        "viewport": finding.viewport,
        "root_cause": _redact_text(finding.root_cause) if finding.root_cause else None,
        "suggested_fix": _redact_text(finding.suggested_fix) if finding.suggested_fix else None,
        "evidence": evidence,
    }

    if finding.screenshot and not str(finding.screenshot).startswith("data:"):
        data["screenshot"] = _screenshot_filename(finding.screenshot)

    return data


def _compact_evidence(finding: Finding, raw: Dict[str, Any]) -> Dict[str, Any]:
    ftype = finding.type.value
    payload: Dict[str, Any] = {}

    if ftype == "accessibility":
        for key in ("html", "selector", "dom_context"):
            if key in raw and raw[key] is not None:
                payload[key] = _compact_value(key, raw[key])

    elif ftype == "network":
        for key in ("url", "status", "duration_ms", "resource_type", "failed", "reason", "method"):
            if key in raw and raw[key] is not None:
                payload[key] = _redact_value(raw[key])

    elif ftype == "layout":
        for key in (
            "gap_px",
            "previous_selector",
            "next_selector",
            "viewport",
            "bounding_box",
        ):
            if key in raw and raw[key] is not None:
                payload[key] = _redact_value(raw[key])
        if finding.screenshot:
            payload["screenshot"] = _screenshot_filename(finding.screenshot)

    elif ftype == "responsive":
        for key in (
            "selector",
            "element_left",
            "element_right",
            "element_width",
            "viewport_width",
            "document_scroll_width",
            "body_scroll_width",
            "parent_overflow_x",
            "parent_overflow",
            "overflow",
        ):
            if key in raw and raw[key] is not None:
                payload[key] = _redact_value(raw[key])
        bbox = raw.get("bounding_box")
        if bbox:
            payload["bounding_box"] = _redact_value(bbox)

    elif ftype == "console":
        payload["message"] = _redact_text(finding.description[:500])
        if raw.get("location"):
            payload["location"] = _redact_value(raw["location"])
        if finding.affected_pages:
            payload["affected_pages"] = finding.affected_pages[:5]

    elif ftype == "functional":
        for key in ("selector", "text", "navigation_changed", "dom_changed", "network_triggered"):
            if key in raw and raw[key] is not None:
                payload[key] = _redact_value(raw[key])
        if raw.get("clicked_selector"):
            payload["clicked_selector"] = _redact_value(raw["clicked_selector"])

    else:
        for key, value in raw.items():
            if key in _EXCLUDED_EVIDENCE_KEYS:
                continue
            if isinstance(value, (list, dict)) and len(json.dumps(value, default=str)) > 400:
                continue
            payload[key] = _compact_value(key, value)

    if finding.title == "Excessive Vertical Gap":
        for gap_key in ("gap_px", "previous_selector", "next_selector"):
            if gap_key in raw:
                payload[gap_key] = _redact_value(raw[gap_key])

    if "clipped" in finding.title.lower() or raw.get("clientHeight") is not None:
        for key in ("clientHeight", "scrollHeight", "overflow", "textLength"):
            if key in raw:
                payload[key] = _redact_value(raw[key])

    return payload


def _compact_value(key: str, value: Any) -> Any:
    if key == "html" and isinstance(value, str):
        return _redact_text(value[:_MAX_HTML_CHARS])
    return _redact_value(value)


def _screenshot_filename(screenshot: str) -> str:
    if screenshot.startswith("data:"):
        return "[base64 omitted]"
    return screenshot.rsplit("/", 1)[-1]


def build_llm_input(finding: Finding) -> Dict[str, Any]:
    """Structured evidence payload sent to the LLM (backward-compatible alias)."""
    compact = compact_finding_for_ai(finding)
    return {
        "finding_id": compact["id"],
        "type": compact["type"],
        "title": compact["title"],
        "description": compact["description"],
        "page_url": compact.get("page_url"),
        "selector": compact.get("selector"),
        "viewport": compact.get("viewport"),
        "root_cause": compact.get("root_cause"),
        "suggested_fix": compact.get("suggested_fix"),
        "evidence": compact.get("evidence", {}),
    }


def _build_prompt(llm_input: Dict[str, Any]) -> str:
    payload = json.dumps(llm_input, default=str, ensure_ascii=False)
    if len(payload) > _MAX_PROMPT_CHARS:
        payload = payload[:_MAX_PROMPT_CHARS] + "…"
    finding_id = llm_input.get("id") or llm_input.get("finding_id", "")
    return (
        f"{SYSTEM_PROMPT}\n\n"
        f"Finding (JSON):\n{payload}\n\n"
        f'Return JSON with finding_id="{finding_id}".'
    )


def parse_ollama_response(raw_text: Optional[str], finding_id: str) -> Dict[str, Any]:
    """Extract and parse JSON from an Ollama generate response."""
    if raw_text is None or not str(raw_text).strip():
        return {
            "_parse_failed": True,
            "reason": "Ollama returned blank response.",
            "finding_id": finding_id,
        }

    text = str(raw_text).strip()

    # Outer Ollama envelope passed as JSON string
    if text.startswith("{"):
        try:
            outer = json.loads(text)
            if isinstance(outer, dict):
                if "verdict" in outer and "finding_id" in outer:
                    return outer
                inner = outer.get("response")
                if isinstance(inner, str) and inner.strip():
                    text = inner.strip()
                elif isinstance(inner, dict):
                    return inner
        except json.JSONDecodeError:
            pass

    fence = _JSON_FENCE_RE.search(text)
    if fence:
        text = fence.group(1).strip()

    text = _strip_trailing_commas(text)
    data = _extract_json_object(text)
    if not data:
        return {
            "_parse_failed": True,
            "reason": "Ollama returned invalid JSON.",
            "finding_id": finding_id,
        }
    return data


def validate_llm_response(raw: str, finding_id: str) -> Dict[str, Any]:
    """Strictly validate LLM JSON output; return safe fallback on failure."""
    parsed = parse_ollama_response(raw, finding_id)
    if parsed.get("_parse_failed"):
        return dict(INVALID_ANNOTATION, reason=parsed.get("reason", INVALID_ANNOTATION["reason"]))
    result = validate_llm_dict(parsed, finding_id)
    if result.get("_validation_failed"):
        return dict(INVALID_ANNOTATION, reason=result.get("reason", INVALID_ANNOTATION["reason"]))
    return result


def validate_llm_dict(data: Dict[str, Any], finding_id: str) -> Dict[str, Any]:
    """Validate a parsed LLM JSON object."""
    if data.get("_parse_failed"):
        return {**data, "_validation_failed": True}

    if str(data.get("finding_id", "")) != finding_id:
        return {"_validation_failed": True, "reason": INVALID_ANNOTATION["reason"]}

    verdict = str(data.get("verdict", "")).lower().strip()
    if verdict not in _VALID_VERDICTS:
        return {"_validation_failed": True, "reason": INVALID_ANNOTATION["reason"]}

    try:
        confidence = float(data.get("confidence", 0))
    except (TypeError, ValueError):
        return {"_validation_failed": True, "reason": INVALID_ANNOTATION["reason"]}

    if not 0.0 <= confidence <= 1.0:
        return {"_validation_failed": True, "reason": INVALID_ANNOTATION["reason"]}

    reason = str(data.get("reason", "")).strip()
    if not reason:
        return {"_validation_failed": True, "reason": INVALID_ANNOTATION["reason"]}

    if _mentions_hallucinated_issues(reason, data):
        return {"_validation_failed": True, "reason": INVALID_ANNOTATION["reason"]}

    improved_fix = data.get("improved_fix")
    if improved_fix is not None:
        improved_fix = str(improved_fix).strip()[:1000] or None

    return {
        "finding_id": finding_id,
        "verdict": verdict,
        "confidence": round(confidence, 2),
        "reason": reason[:500],
        "improved_fix": improved_fix,
    }


def _extract_json_object(text: str) -> Optional[Dict[str, Any]]:
    text = text.strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    start = text.find("{")
    while start != -1:
        candidate = _balanced_brace_slice(text, start)
        if candidate:
            cleaned = _strip_trailing_commas(candidate)
            try:
                parsed = json.loads(cleaned)
                if isinstance(parsed, dict) and "verdict" in parsed:
                    return parsed
            except json.JSONDecodeError:
                pass
        start = text.find("{", start + 1)
    return None


def _balanced_brace_slice(text: str, start: int) -> Optional[str]:
    depth = 0
    in_string = False
    escape = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    return None


def _strip_trailing_commas(text: str) -> str:
    return re.sub(r",\s*([}\]])", r"\1", text)


def _mentions_hallucinated_issues(reason: str, data: Dict[str, Any]) -> bool:
    """Reject outputs that invent extra finding IDs."""
    extra_ids = re.findall(r"\b[a-f0-9]{12}\b", json.dumps(data))
    if len(extra_ids) > 1:
        return True
    hallucination_markers = (
        "also found",
        "another issue",
        "additional issue",
        "separate finding",
        "new issue",
        "other problems",
    )
    lower = reason.lower()
    return any(marker in lower for marker in hallucination_markers)


def _apply_annotation(finding: Finding, annotation: Dict[str, Any], *, success: bool) -> None:
    finding.ai_verdict = annotation.get("verdict")
    finding.ai_confidence = annotation.get("confidence")
    finding.ai_reason = annotation.get("reason")
    finding.improved_fix = annotation.get("improved_fix")
    finding.ai_status = "reviewed" if success else "failed"
    if finding.evidence is None:
        finding.evidence = {}
    finding.evidence["ai_verdict"] = finding.ai_verdict
    finding.evidence["ai_confidence"] = finding.ai_confidence
    finding.evidence["ai_reason"] = finding.ai_reason
    finding.evidence["ai_status"] = finding.ai_status
    if finding.improved_fix:
        finding.evidence["improved_fix"] = finding.improved_fix


def _model_installed(model: str, installed: List[str]) -> bool:
    if model in installed:
        return True
    # Ollama may report names with :latest suffix omitted or added
    base = model.split(":")[0]
    for name in installed:
        if name == model or name.split(":")[0] == base:
            return True
    return False


def _ollama_available() -> bool:
    return check_ollama_health(AI_CONFIG)["available"]


def _call_ollama(prompt: str) -> Optional[str]:
    try:
        import httpx  # type: ignore
    except Exception:  # pragma: no cover
        return None

    url = f"{AI_CONFIG.ollama_url.rstrip('/')}/api/generate"
    payload = {
        "model": AI_CONFIG.model,
        "prompt": prompt,
        "stream": False,
        "format": "json",
        "options": {
            "temperature": 0,
            "num_predict": 512,
        },
    }
    try:
        with httpx.Client(timeout=AI_CONFIG.timeout_seconds) as client:
            resp = client.post(url, json=payload)
            logger.debug("Ollama generate HTTP %s", resp.status_code)
            if resp.status_code != 200:
                logger.warning("Ollama returned HTTP %s: %s", resp.status_code, resp.text[:200])
                return None
            body = resp.text
            if _debug_enabled():
                logger.debug("Ollama raw response (first 500 chars): %s", body[:500])
            data = resp.json()
            if isinstance(data, dict):
                inner = data.get("response")
                if isinstance(inner, str):
                    return inner
                if isinstance(inner, dict):
                    return json.dumps(inner)
                if "verdict" in data:
                    return json.dumps(data)
            return body
    except Exception as exc:  # noqa: BLE001
        logger.warning("Ollama call failed: %s", exc)
        return None


def _debug_enabled() -> bool:
    if os.getenv("QA_DEBUG", "").lower() in ("1", "true", "yes"):
        return True
    return logger.isEnabledFor(logging.DEBUG)


def _redact_text(text: str) -> str:
    return _SECRET_VALUE_RE.sub(_redact_match, text)


def _redact_match(match: re.Match) -> str:
    if match.group(1):
        val = match.group(1)
        return _redact_secret(val)
    prefix = match.group(2) or ""
    val = match.group(3) or ""
    return f"{prefix}{_redact_secret(val)}"


def _redact_secret(value: str) -> str:
    if len(value) <= 10:
        return "***"
    return f"{value[:6]}...{value[-4:]}"


def _redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return _redact_text(value)
    if isinstance(value, dict):
        return {k: _redact_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_value(v) for v in value[:20]]
    return value


# Backward-compatible alias for tests
def _parse_response(raw: str, finding_id: str) -> Optional[Dict[str, Any]]:
    result = validate_llm_response(raw, finding_id)
    if result.get("reason") == INVALID_ANNOTATION["reason"]:
        return result
    return result
