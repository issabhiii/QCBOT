"""Debug script for Ollama AI verification.

Run from QCbot root:
    python scripts/test_ollama_verifier.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.config import AI_CONFIG
from backend.models import Finding, FindingType, Severity
from backend.services.ai_verifier import (
    _build_prompt,
    _call_ollama,
    check_ollama_health,
    compact_finding_for_ai,
    parse_ollama_response,
    validate_llm_dict,
)


def _sample_finding() -> Finding:
    return Finding(
        id="samplefind01",
        type=FindingType.ACCESSIBILITY,
        severity=Severity.HIGH,
        title="Image missing alt text",
        description="An img element has no alt attribute.",
        page_url="http://127.0.0.1:5173/",
        selector="img.hero-logo",
        viewport="desktop (1440x900)",
        root_cause="Missing alt attribute on img.hero-logo",
        suggested_fix='Add alt="Company logo" to the img element.',
        evidence={
            "html": '<img class="hero-logo" src="/logo.png">',
            "selector": "img.hero-logo",
            "dom_context": "header > img.hero-logo",
        },
    )


def main() -> int:
    print("=== AI Config ===")
    print(f"  enabled:          {AI_CONFIG.enabled}")
    print(f"  provider:         {AI_CONFIG.provider}")
    print(f"  model:            {AI_CONFIG.model}")
    print(f"  ollama_url:       {AI_CONFIG.ollama_url}")
    print(f"  timeout_seconds:  {AI_CONFIG.timeout_seconds}")
    print(f"  max_findings:     {AI_CONFIG.max_findings}")
    print()

    print("=== Ollama Health ===")
    health = check_ollama_health(AI_CONFIG)
    print(json.dumps(health, indent=2))
    print()

    if not health.get("available"):
        print("Ollama not ready — fix connectivity or pull the model, then retry.")
        return 1

    finding = _sample_finding()
    compact = compact_finding_for_ai(finding)
    prompt = _build_prompt(compact)

    print("=== Sample Finding (compact) ===")
    print(json.dumps(compact, indent=2))
    print()

    print("=== Calling Ollama /api/generate ===")
    raw = _call_ollama(prompt)
    print("--- Raw response ---")
    print(raw if raw else "(blank/None)")
    print()

    print("=== Parsed Response ===")
    parsed = parse_ollama_response(raw, finding.id)
    print(json.dumps(parsed, indent=2))
    print()

    print("=== Validated Verdict ===")
    validated = validate_llm_dict(parsed, finding.id)
    if validated.get("_validation_failed") or validated.get("_parse_failed"):
        print(f"Validation failed: {validated.get('reason', 'unknown')}")
        return 1

    print(json.dumps(validated, indent=2))
    print()
    print(f"Verdict: {validated.get('verdict')} (confidence {validated.get('confidence')})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
