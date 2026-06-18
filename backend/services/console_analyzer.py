"""Console message analysis — findings, security, and live stream."""

from __future__ import annotations

import re
from typing import Dict, List, Tuple

from ..models import ConsoleMessage, Finding, FindingType, PageCapture, Severity
from ..services.console_filters import should_suppress_console_message
from ..services.failure_recording import build_failure_recording

# Secret / PII patterns in console output
_SECRET_PATTERNS: Tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\b(api[_-]?key|apikey)\s*[:=]\s*['\"]?[a-zA-Z0-9_\-]{8,}",
        r"\b(bearer|token|jwt|secret|password|passwd|otp)\s*[:=]\s*['\"]?[^\s'\"]{6,}",
        r"\b(sk_live|sk_test|AKIA[0-9A-Z]{16})\b",
        r"authorization\s*[:=]\s*['\"]?bearer\s+[^\s'\"]+",
        r"\bsession[_-]?id\s*[:=]\s*['\"]?[a-zA-Z0-9\-]{8,}",
    )
)

_FAILED_RESOURCE_MARKERS = ("failed to load", "404", "net::err", "refused to execute")


def collect_console_logs(pages: List[PageCapture]) -> List[Dict]:
    """Flatten console messages for the live console panel."""
    logs: List[Dict] = []
    for page in pages:
        for msg in page.console_messages:
            logs.append(
                {
                    "level": msg.level,
                    "text": msg.text,
                    "location": msg.location,
                    "page_url": page.url,
                }
            )
    return logs


def analyze_console_messages(pages: List[PageCapture]) -> List[Finding]:
    """Turn console messages into objective findings (not every log)."""
    findings: List[Finding] = []
    for page in pages:
        for msg in page.console_messages:
            level = (msg.level or "").lower()
            text = msg.text or ""

            # Security: secrets in console
            for pattern in _SECRET_PATTERNS:
                if pattern.search(text):
                    findings.append(
                        Finding(
                            type=FindingType.SECURITY,
                            severity=Severity.CRITICAL,
                            title="Sensitive data logged to console",
                            description=_redact_secret(text[:300]),
                            recommendation=(
                                "Remove production console logs. Guard debug output behind a flag. "
                                "Never log secrets, tokens, or user data."
                            ),
                            page_url=page.url,
                            evidence={"location": msg.location, "level": level},
                            qc_priority="P2",
                            failure_recording=build_failure_recording(
                                page_url=page.url,
                                console_context=[msg],
                                steps=["Console message contained sensitive pattern"],
                            ),
                        )
                    )
                    break

            if should_suppress_console_message(text, level):
                continue

            text_lower = text.lower()

            # Failed resource loads → network finding
            if level == "error" and any(m in text_lower for m in _FAILED_RESOURCE_MARKERS):
                findings.append(
                    Finding(
                        type=FindingType.NETWORK,
                        severity=Severity.MEDIUM,
                        title="Failed resource in console",
                        description=text[:300],
                        recommendation="Fix the failing asset or endpoint.",
                        page_url=page.url,
                        evidence={"location": msg.location},
                        qc_priority="P0",
                    )
                )
                continue

            # App console.error
            if level == "error":
                findings.append(
                    Finding(
                        type=FindingType.CONSOLE,
                        severity=Severity.HIGH,
                        title="JavaScript console error",
                        description=text[:300],
                        recommendation=(
                            "Resolve the runtime error. Remove production console.error calls "
                            "or guard them behind a debug flag."
                        ),
                        page_url=page.url,
                        evidence={"location": msg.location},
                        qc_priority="P0",
                        failure_recording=build_failure_recording(
                            page_url=page.url,
                            console_context=[msg],
                            steps=["console.error surfaced during page load"],
                        ),
                    )
                )
    return findings


def _redact_secret(text: str) -> str:
    return re.sub(
        r"([:=]\s*['\"]?)([^\s'\"]{4})[^\s'\"]*",
        r"\1\2***REDACTED***",
        text,
    )
