"""Console message filtering for the testing agent.

Framework and dev-server noise is suppressed so real application errors
surface as findings.
"""

from __future__ import annotations

import re
from typing import Pattern, Tuple

# Patterns matched case-insensitively against console text.
_SUPPRESSED_PATTERNS: Tuple[Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"React Router Future Flag Warning",
        r"\[vite\]\s+connecting",
        r"\[vite\]\s+connected",
        r"Download the React DevTools",
        r"source\s*map",
        r"Failed to parse source map",
        r"DevTools failed to load source map",
        r"\[hmr\]",
        r"hot updated",
        r"Fast Refresh",
        r"Lit is in dev mode",
    )
)

# Warning-level messages that indicate real app issues despite being warnings.
_APP_IMPACTING_WARNING_MARKERS: Tuple[str, ...] = (
    "bootstrap failed",
    "telemetry",
    "hydrat",
    "uncaught",
    "failed to",
    "error:",
)


def should_suppress_console_message(text: str, level: str) -> bool:
    """Return True when a console message should not become a finding."""
    if not text:
        return True

    normalized_level = (level or "").lower()
    for pattern in _SUPPRESSED_PATTERNS:
        if pattern.search(text):
            return True

    if normalized_level in ("warning", "warn"):
        lower = text.lower()
        if not any(marker in lower for marker in _APP_IMPACTING_WARNING_MARKERS):
            return True

    return False
