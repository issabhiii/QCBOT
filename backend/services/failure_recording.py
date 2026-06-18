"""Failure recording evidence for reproducible QC findings."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from ..models import ConsoleMessage, NetworkRequest


def build_failure_recording(
    *,
    page_url: str,
    viewport: Optional[str] = None,
    browser: str = "chromium",
    steps: Optional[List[str]] = None,
    before_screenshot: Optional[str] = None,
    after_screenshot: Optional[str] = None,
    console_context: Optional[List[ConsoleMessage]] = None,
    network_context: Optional[List[NetworkRequest]] = None,
    selector: Optional[str] = None,
    action: Optional[str] = None,
) -> Dict[str, Any]:
    """Build a failure_recording payload attached to findings."""
    recording: Dict[str, Any] = {
        "page_url": page_url,
        "viewport": viewport,
        "browser": browser,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "steps": steps or [],
    }
    if before_screenshot:
        recording["before_screenshot"] = before_screenshot
    if after_screenshot:
        recording["after_screenshot"] = after_screenshot
    if selector:
        recording["selector"] = selector
    if action:
        recording["action"] = action
    if console_context:
        recording["console_context"] = [c.to_dict() for c in console_context[-10:]]
    if network_context:
        recording["network_context"] = [n.to_dict() for n in network_context[-15:]]
    return recording
