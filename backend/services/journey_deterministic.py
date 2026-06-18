"""Deterministic fault collection during live journey sessions (zero LLM)."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set
from urllib.parse import urljoin, urlparse

import httpx

from ..config import QC_CONFIG
from ..logging_config import get_logger

logger = get_logger(__name__)

PublishFn = Callable[[str, str, Dict[str, Any]], None]


@dataclass
class JourneyFault:
    category: str
    severity: str
    message: str
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "category": self.category,
            "severity": self.severity,
            "message": self.message,
            "timestamp": self.timestamp,
        }


@dataclass
class JourneyDeterministicState:
    session_id: str
    target_url: str
    viewport_mode: str
    publish: Optional[PublishFn] = None
    faults: List[JourneyFault] = field(default_factory=list)
    seen: Set[str] = field(default_factory=set)


class JourneyDeterministicPipeline:
    """Attach Playwright listeners; collect objective faults during a journey."""

    def __init__(self, state: JourneyDeterministicState) -> None:
        self.state = state

    def attach(self, page) -> None:
        page.on("pageerror", self._on_page_error)
        page.on("console", self._on_console)
        page.on("requestfailed", self._on_request_failed)
        page.on("response", self._on_response)

    def run_boundary_checks(self, page) -> None:
        self._emit("boundary_scan", "Running deterministic boundary checks")
        self._validate_images(page)
        self._scan_internal_links(page)
        if self.state.viewport_mode == "mobile":
            self._scan_touch_targets(page)

    def _on_page_error(self, error: Exception) -> None:
        self._record("CONSOLE_ERROR", "CRITICAL", f"Unhandled page exception: {error}")

    def _on_console(self, message) -> None:
        level = message.type
        text = (message.text or "").strip()
        if level not in {"error", "assert"} and "failed" not in text.lower():
            return
        self._record("CONSOLE_ERROR", "HIGH", f"Console {level}: {text}")

    def _on_request_failed(self, request) -> None:
        failure = request.failure
        failure_text = failure if isinstance(failure, str) else str(failure)
        self._record(
            "REQUEST_FAILED",
            "HIGH",
            f"{request.method} {request.resource_type} failed for {request.url}: {failure_text}",
        )

    def _on_response(self, response) -> None:
        status = response.status
        if status < 400:
            return
        resource_type = response.request.resource_type
        category = "ASSET_404" if resource_type in {"image", "media", "stylesheet", "script"} else "HTTP_ERROR"
        severity = "HIGH" if status >= 500 else "MEDIUM"
        self._record(
            category,
            severity,
            f"HTTP {status} on {response.request.method} {response.url} (resource={resource_type})",
        )

    def _validate_images(self, page) -> None:
        try:
            page.wait_for_load_state("networkidle", timeout=15000)
        except Exception:
            pass
        grace = max(1000, QC_CONFIG.image_load_grace_ms)
        page.wait_for_timeout(grace)
        broken = page.evaluate(
            """() => Array.from(document.images)
              .map((img, index) => ({
                index,
                src: img.currentSrc || img.src || "",
                complete: img.complete,
                naturalWidth: img.naturalWidth,
              }))
              .filter((img) => !img.complete || img.naturalWidth <= 0)"""
        )
        for asset in broken or []:
            self._record(
                "ASSET_404",
                "HIGH",
                f"Broken image at index {asset['index']}: {asset.get('src') or '<empty-src>'}",
            )

    def _scan_internal_links(self, page) -> None:
        current_url = page.url or self.state.target_url
        target_host = urlparse(self.state.target_url).netloc.lower()
        anchors = page.evaluate(
            """() => Array.from(document.querySelectorAll("a[href]")).map((a) => ({
              href: a.getAttribute("href") || "",
              text: (a.innerText || a.getAttribute("aria-label") || "").trim(),
            }))"""
        )
        urls: Dict[str, str] = {}
        for anchor in anchors or []:
            raw = (anchor.get("href") or "").strip()
            if not raw or raw.startswith(("#", "javascript:", "mailto:", "tel:")):
                continue
            absolute = urljoin(current_url, raw)
            parsed = urlparse(absolute)
            if parsed.scheme not in {"http", "https"}:
                continue
            if parsed.netloc.lower() != target_host:
                continue
            urls.setdefault(parsed._replace(fragment="").geturl(), anchor.get("text") or "")

        timeout = httpx.Timeout(10.0, connect=5.0)
        with httpx.Client(follow_redirects=True, timeout=timeout) as client:
            for url, text in urls.items():
                try:
                    response = client.head(url)
                    status = response.status_code
                    if status in {405, 501}:
                        response = client.get(url)
                        status = response.status_code
                    if status >= 400:
                        label = f" [{text}]" if text else ""
                        self._record(
                            "BROKEN_LINK",
                            "HIGH" if status >= 500 else "MEDIUM",
                            f"Internal link returned {status}: {url}{label}",
                        )
                except httpx.HTTPError as exc:
                    self._record("BROKEN_LINK", "HIGH", f"Link check failed for {url}: {exc}")

    def _scan_touch_targets(self, page) -> None:
        issues = page.evaluate(
            """() => {
              const selectors = ["button", "a[href]", "input", "[role='button']"];
              return Array.from(document.querySelectorAll(selectors.join(",")))
                .map((node, index) => {
                  const rect = node.getBoundingClientRect();
                  const style = window.getComputedStyle(node);
                  const label = node.getAttribute("aria-label")
                    || node.getAttribute("name")
                    || (node.textContent || "").trim()
                    || node.id
                    || node.tagName.toLowerCase();
                  return {
                    index, label, tag: node.tagName.toLowerCase(),
                    width: Math.round(rect.width), height: Math.round(rect.height),
                    visible: rect.width > 0 && rect.height > 0
                      && style.display !== "none" && style.visibility !== "hidden",
                  };
                })
                .filter((n) => n.visible && (n.width < 48 || n.height < 48));
            }"""
        )
        for issue in issues or []:
            self._record(
                "TOUCH_TARGET",
                "MEDIUM",
                f"Small touch target for {issue['tag']} '{issue['label']}' "
                f"({issue['width']}x{issue['height']})",
            )

    def _record(self, category: str, severity: str, message: str) -> None:
        fingerprint = f"{category}|{severity}|{message}"
        if fingerprint in self.state.seen:
            return
        self.state.seen.add(fingerprint)
        fault = JourneyFault(category=category, severity=severity, message=message)
        self.state.faults.append(fault)
        logger.warning("%s %s", category, message)
        self._emit("deterministic_fault", message, {"category": category, "severity": severity, "fault": fault.to_dict()})

    def _emit(self, event_type: str, message: str, payload: Optional[Dict[str, Any]] = None) -> None:
        if self.state.publish:
            self.state.publish(event_type, message, payload or {})
