"""Browser automation service.

The platform prefers **Playwright** for full-fidelity exploration (screenshots,
console logs, network timing, layout probing and in-browser axe-core). When
Playwright or its browsers are not installed, an **HTTP fallback** built on
``httpx`` + BeautifulSoup still provides page titles, status codes, link
discovery and HTML for the offline accessibility audit.

Both implementations expose the same :class:`Explorer` interface, so the
exploration agent does not care which one is active. ``create_explorer`` picks
the best available option.
"""

from __future__ import annotations

import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Deque, List, Optional, Set, Tuple
from urllib.parse import urljoin, urlparse

from ..config import QC_CONFIG, SCREENSHOTS_DIR, THRESHOLDS, USER_AGENT, VIEWPORTS, Thresholds, Viewport
from ..logging_config import get_logger
from ..models import (
    ConsoleMessage,
    NetworkRequest,
    PageCapture,
    ViewportCapture,
)
from .accessibility_analyzer import get_axe_script
from .asset_validator import collect_broken_assets
from .bbox_enricher import collect_element_boxes
from .interaction_tester import probe_non_functional_buttons
from .spa_navigation import (
    canonical_seed,
    discover_navigation_targets,
    is_github_pages_host,
    is_in_app_scope,
    normalize_app_url,
)
from .url_filters import is_download_navigation_error, is_download_url
from .visual_analyzer import LAYOUT_PROBE_JS

logger = get_logger(__name__)

_SLUG_RE = re.compile(r"[^A-Za-z0-9]+")


@dataclass(frozen=True)
class _PendingClick:
    """Click path from the seed page to reach a new view."""

    replay_selectors: Tuple[str, ...]
    selector: str
    text: str


def _slug(url: str) -> str:
    parsed = urlparse(url)
    raw = (parsed.path or "/") + (("-" + parsed.query) if parsed.query else "")
    slug = _SLUG_RE.sub("-", raw).strip("-")
    return (slug or "home")[:60]


def extract_links(html: str, base_url: str) -> List[str]:
    """Extract absolute links from HTML using BeautifulSoup."""
    try:
        from bs4 import BeautifulSoup  # type: ignore
    except Exception:  # pragma: no cover
        return []
    soup = BeautifulSoup(html, "html.parser")
    links: List[str] = []
    for anchor in soup.find_all("a", href=True):
        href = anchor["href"].strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        links.append(urljoin(base_url, href))
    return links


# --------------------------------------------------------------------------- #
# Explorer interface
# --------------------------------------------------------------------------- #
class Explorer(ABC):
    """Common interface for page-capturing back-ends."""

    #: Human-readable name of the back-end.
    name: str = "explorer"
    #: Whether this back-end produces screenshots / layout metrics.
    rich: bool = False

    def __enter__(self) -> "Explorer":
        self.start()
        return self

    def __exit__(self, *exc) -> None:
        self.stop()

    def start(self) -> None:  # pragma: no cover - trivial
        pass

    def stop(self) -> None:  # pragma: no cover - trivial
        pass

    @abstractmethod
    def capture_page(self, url: str, report_id: str) -> PageCapture:
        """Capture a single page."""

    def explore_app(self, seed_url: str, report_id: str) -> List[PageCapture]:
        """Discover pages via scoped link crawl (HTTP fallback)."""
        from collections import deque

        from .spa_navigation import is_in_app_scope as _in_scope

        seed = canonical_seed(seed_url)
        visited: Set[str] = set()
        captures: List[PageCapture] = []
        queue: Deque[Tuple[str, int]] = deque([(seed, 0)])

        while queue and len(captures) < THRESHOLDS.max_pages:
            url, depth = queue.popleft()
            if url in visited:
                continue
            if not _in_scope(seed, url):
                continue
            visited.add(url)
            capture = self.capture_page(url, report_id)
            capture.discovered_via = "seed" if url == seed else "direct"
            captures.append(capture)
            if depth >= THRESHOLDS.max_depth:
                continue
            for link in capture.links:
                norm = canonical_seed(link)
                if norm not in visited and _in_scope(seed, norm):
                    queue.append((norm, depth + 1))
        return captures


# --------------------------------------------------------------------------- #
# Playwright implementation
# --------------------------------------------------------------------------- #
class PlaywrightExplorer(Explorer):
    """Full-fidelity explorer backed by Playwright (sync API)."""

    name = "playwright"
    rich = True

    def __init__(
        self,
        screenshots_dir: Path = SCREENSHOTS_DIR,
        viewports: tuple[Viewport, ...] = VIEWPORTS,
        thresholds: Thresholds = THRESHOLDS,
    ) -> None:
        self._screenshots_dir = Path(screenshots_dir)
        self._screenshots_dir.mkdir(parents=True, exist_ok=True)
        self._viewports = viewports
        self._thresholds = thresholds
        self._axe_script = get_axe_script()
        self._pw = None
        self._browser = None

    @property
    def _pass_timeout_ms(self) -> int:
        from ..config import QC_CONFIG

        return min(self._thresholds.nav_timeout_ms, QC_CONFIG.pass_timeout_seconds * 1000)

    @staticmethod
    def is_available() -> bool:
        try:
            from playwright.sync_api import sync_playwright  # type: ignore  # noqa: F401
        except Exception:
            return False
        return True

    def start(self) -> None:
        from playwright.sync_api import sync_playwright  # type: ignore

        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=True)
        logger.info("Playwright chromium launched")

    def stop(self) -> None:
        try:
            if self._browser:
                self._browser.close()
        finally:
            if self._pw:
                self._pw.stop()
        logger.info("Playwright stopped")

    def capture_page(self, url: str, report_id: str) -> PageCapture:
        if is_download_url(url):
            return self._verify_download_url(url)

        capture = PageCapture(url=url)
        primary_viewport = self._viewports[0]

        for index, viewport in enumerate(self._viewports):
            try:
                self._capture_viewport(url, report_id, viewport, capture, is_primary=index == 0)
            except Exception as exc:  # noqa: BLE001
                if is_download_navigation_error(str(exc)):
                    return self._verify_download_url(url)
                logger.warning("Capture failed for %s @ %s: %s", url, viewport.name, exc)
                if index == 0:
                    capture.error = str(exc)
        if capture.error and is_download_navigation_error(capture.error):
            return self._verify_download_url(url)
        return capture

    def explore_app(self, seed_url: str, report_id: str) -> List[PageCapture]:
        """Discover and capture pages through user-visible navigation (SPA-safe)."""
        from collections import deque

        from .event_bus import emit_scan_event, update_scan_state

        seed = canonical_seed(seed_url)
        captures: List[PageCapture] = []
        visited_urls: Set[str] = set()
        queued_clicks: Set[Tuple[Tuple[str, ...], str]] = set()
        click_queue: Deque[_PendingClick] = deque()

        primary_vp = self._viewports[0]
        context = self._browser.new_context(
            viewport={"width": primary_vp.width, "height": primary_vp.height},
            user_agent=USER_AGENT,
        )
        page = context.new_page()
        network: List[NetworkRequest] = []
        console: List[ConsoleMessage] = []
        self._attach_page_listeners(page, network, console)

        def _use_primary_viewport() -> None:
            page.set_viewport_size({"width": primary_vp.width, "height": primary_vp.height})
            page.wait_for_timeout(200)

        emit_scan_event("page_scanning", f"Opening {seed}", {"url": seed, "mode": "interactive"})
        update_scan_state(current_page=seed, current_action="Opening seed URL")
        try:
            self._goto_and_settle(page, seed)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to open seed %s: %s", seed, exc)
            emit_scan_event("task_timeout", f"open {seed} failed: {exc}", {"task": f"open {seed}"})
            context.close()
            return captures

        visited_fingerprints: Set[str] = set()

        def record_page(via: str, nav_selector: Optional[str], replay: Tuple[str, ...]) -> None:
            actual = normalize_app_url(page.url)
            fingerprint = self._page_fingerprint(page)
            if fingerprint in visited_fingerprints:
                return
            if not is_in_app_scope(seed, actual):
                return
            if len(captures) >= self._thresholds.max_pages:
                return
            visited_fingerprints.add(fingerprint)
            visited_urls.add(actual)
            emit_scan_event(
                "page_scanning",
                f"Capturing {actual}",
                {"url": actual, "via": via, "index": len(captures) + 1},
            )
            update_scan_state(current_page=actual, current_action=f"Capturing {actual}")
            network.clear()
            console.clear()
            try:
                capture = self._capture_page_all_viewports(
                    page,
                    actual,
                    report_id,
                    discovered_via=via,
                    navigation_selector=nav_selector,
                    network=network,
                    console=console,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Capture failed for %s: %s", actual, exc)
                emit_scan_event("task_timeout", f"capture {actual} failed: {exc}", {"task": f"capture {actual}"})
                return
            captures.append(capture)
            emit_scan_event(
                "page_discovered",
                f"Captured {actual} via {via}",
                {"url": actual, "via": via, "title": capture.title},
            )
            _use_primary_viewport()
            for target in discover_navigation_targets(page):
                sel = target.get("selector")
                if not sel:
                    continue
                href = target.get("href")
                if href:
                    from urllib.parse import urljoin

                    resolved = canonical_seed(urljoin(page.url, href))
                    if not is_in_app_scope(seed, resolved):
                        continue
                key = (replay, sel)
                if key in queued_clicks:
                    continue
                if len(replay) + 1 >= self._thresholds.max_depth:
                    continue
                queued_clicks.add(key)
                click_queue.append(
                    _PendingClick(
                        replay_selectors=replay,
                        selector=sel,
                        text=target.get("text", ""),
                    )
                )

        record_page("seed", None, ())
        while click_queue and len(captures) < self._thresholds.max_pages:
            pending = click_queue.popleft()
            try:
                self._goto_and_settle(page, seed)
            except Exception as exc:  # noqa: BLE001
                logger.debug("Goto seed failed during click replay: %s", exc)
                continue
            _use_primary_viewport()
            if not self._replay_clicks(page, pending.replay_selectors):
                continue
            emit_scan_event(
                "click_action",
                f"Clicking: {pending.text or pending.selector}",
                {"selector": pending.selector, "text": pending.text},
            )
            update_scan_state(current_action=f"Clicking {pending.text or pending.selector}")
            try:
                locator = page.locator(pending.selector)
                if locator.count() == 0:
                    continue
                before_url = normalize_app_url(page.url)
                before_fp = self._page_fingerprint(page)
                locator.first.click(timeout=self._pass_timeout_ms)
                self._wait_for_settle(page)
                after_url = normalize_app_url(page.url)
                after_fp = self._page_fingerprint(page)
                if after_url == before_url and after_fp == before_fp:
                    continue
            except Exception as exc:  # noqa: BLE001
                logger.debug("Navigation click failed %s: %s", pending.selector, exc)
                continue

            new_replay = pending.replay_selectors + (pending.selector,)
            record_page("click", pending.selector, new_replay)

        self._validate_deeplinks(seed, captures)
        context.close()
        logger.info("Interactive exploration captured %d pages from %s", len(captures), seed)
        return captures

    def _goto_and_settle(self, page, url: str) -> None:
        page.goto(url, wait_until="load", timeout=self._thresholds.nav_timeout_ms)
        from .consent_handler import dismiss_cookie_consent

        dismiss_cookie_consent(page)
        self._wait_for_settle(page)

    def _wait_for_settle(self, page) -> None:
        try:
            page.wait_for_load_state("networkidle", timeout=4000)
        except Exception:  # noqa: BLE001
            pass
        try:
            page.wait_for_function(
                "() => document.body && document.body.innerText.trim().length > 0",
                timeout=3000,
            )
        except Exception:  # noqa: BLE001
            pass
        page.wait_for_timeout(300)

    @staticmethod
    def _page_fingerprint(page) -> str:
        """Identify a rendered view when client-side routing keeps the same URL."""
        try:
            return page.evaluate(
                """() => {
                  const path = window.location.pathname.replace(/\\/$/, '') || '/';
                  const h1 = document.querySelector('h1');
                  const title = h1 ? h1.textContent.trim() : '';
                  const main = document.querySelector('main');
                  const snippet = (main || document.body).innerText.trim().slice(0, 120);
                  return path + '::' + title + '::' + snippet;
                }"""
            ) or normalize_app_url(page.url)
        except Exception:  # noqa: BLE001
            return normalize_app_url(page.url)

    def _replay_clicks(self, page, selectors: Tuple[str, ...]) -> bool:
        for selector in selectors:
            try:
                locator = page.locator(selector)
                if locator.count() == 0:
                    return False
                locator.first.click(timeout=self._pass_timeout_ms)
                self._wait_for_settle(page)
            except Exception:  # noqa: BLE001
                return False
        return True

    def _capture_page_all_viewports(
        self,
        page,
        url: str,
        report_id: str,
        discovered_via: str,
        navigation_selector: Optional[str],
        network: List[NetworkRequest],
        console: List[ConsoleMessage],
    ) -> PageCapture:
        capture = PageCapture(
            url=url,
            discovered_via=discovered_via,
            navigation_selector=navigation_selector,
        )

        for index, viewport in enumerate(self._viewports):
            if index > 0:
                page.set_viewport_size({"width": viewport.width, "height": viewport.height})
                page.wait_for_timeout(350)
            self._capture_viewport_on_page(
                page, url, report_id, viewport, capture, is_primary=index == 0,
                network=network if index == 0 else [],
                console=console if index == 0 else [],
            )
        if len(self._viewports) > 1:
            primary = self._viewports[0]
            page.set_viewport_size({"width": primary.width, "height": primary.height})
            page.wait_for_timeout(200)
        return capture

    def _validate_deeplinks(self, seed: str, captures: List[PageCapture]) -> None:
        """Secondary check: direct URL access vs click navigation (GitHub Pages SPAs)."""
        for capture in captures:
            if capture.discovered_via != "click" or capture.url == seed:
                capture.deeplink_supported = True
                continue
            test_ctx = self._browser.new_context(user_agent=USER_AGENT)
            test_page = test_ctx.new_page()
            supported = True
            try:
                response = test_page.goto(
                    capture.url, wait_until="load", timeout=self._thresholds.nav_timeout_ms
                )
                status = response.status if response else None
                if status and status >= 400:
                    supported = False
                elif is_github_pages_host(capture.url):
                    body = (test_page.content() or "").lower()
                    if "there isn't a github pages site here" in body or "404" in (test_page.title() or "").lower():
                        supported = False
            except Exception:  # noqa: BLE001
                supported = False
            finally:
                test_ctx.close()
            capture.deeplink_supported = supported

    @staticmethod
    def _attach_page_listeners(page, network: List[NetworkRequest], console: List[ConsoleMessage]) -> None:
        request_starts: dict = {}

        def on_request(request) -> None:
            request_starts[id(request)] = time.perf_counter()

        def on_response(response) -> None:
            try:
                start = request_starts.pop(id(response.request), None)
                duration = None
                if start is not None:
                    duration = round((time.perf_counter() - start) * 1000.0, 1)
                network.append(
                    NetworkRequest(
                        url=response.url,
                        method=response.request.method,
                        status=response.status,
                        resource_type=response.request.resource_type,
                        duration_ms=duration,
                    )
                )
            except Exception:  # noqa: BLE001
                pass

        def on_request_failed(request) -> None:
            network.append(
                NetworkRequest(
                    url=request.url,
                    method=request.method,
                    resource_type=request.resource_type,
                    failed=True,
                    error_text=getattr(request.failure, "error_text", None)
                    if request.failure
                    else "request failed",
                )
            )

        def on_console(msg) -> None:
            console.append(
                ConsoleMessage(
                    level=msg.type,
                    text=msg.text,
                    location=str(msg.location.get("url")) if msg.location else None,
                )
            )

        page.on("request", on_request)
        page.on("response", on_response)
        page.on("requestfailed", on_request_failed)
        page.on("console", on_console)
        page.on("pageerror", lambda err: console.append(ConsoleMessage(level="error", text=str(err))))

    def _capture_viewport_on_page(
        self,
        page,
        url: str,
        report_id: str,
        viewport: Viewport,
        capture: PageCapture,
        is_primary: bool,
        network: List[NetworkRequest],
        console: List[ConsoleMessage],
    ) -> None:
        from .event_bus import emit_scan_event, update_scan_state

        emit_scan_event(
            "viewport_changed",
            f"Switching to {viewport.name} viewport ({viewport.width}x{viewport.height})",
            {"viewport": viewport.name, "width": viewport.width, "height": viewport.height, "url": url},
        )
        update_scan_state(current_viewport=viewport.name, current_action=f"Capturing {viewport.name}")

        if is_primary:
            try:
                page.wait_for_response(
                    lambda r: "/api/metrics" in r.url,
                    timeout=self._thresholds.slow_request_ms + 2000,
                )
            except Exception:  # noqa: BLE001
                pass

        try:
            layout_metrics = page.evaluate(LAYOUT_PROBE_JS) or {}
        except Exception as exc:  # noqa: BLE001
            logger.debug("Layout probe failed: %s", exc)
            layout_metrics = {}

        try:
            selectors: list = []
            for el in layout_metrics.get("overflowElements", []):
                if el.get("selector"):
                    selectors.append(el["selector"])
            for clip in layout_metrics.get("clippedText", []):
                if clip.get("selector"):
                    selectors.append(clip["selector"])
            for sel in ("img:not([alt])", "input", "button", "a.social-link", "blockquote.testimonial-quote"):
                selectors.append(sel)
            layout_metrics["elementBoxes"] = collect_element_boxes(page, selectors)
        except Exception as exc:  # noqa: BLE001
            logger.debug("BBox collection failed: %s", exc)

        screenshot_rel = self._save_screenshot(page, url, report_id, viewport)
        if screenshot_rel:
            emit_scan_event(
                "screenshot_taken",
                f"Screenshot captured ({viewport.name})",
                {"screenshot": screenshot_rel, "viewport": viewport.name, "url": url},
            )
            update_scan_state(current_screenshot=screenshot_rel, current_page=url)

        vp_capture = ViewportCapture(
            viewport=viewport.name,
            width=viewport.width,
            height=viewport.height,
            screenshot=screenshot_rel,
            scroll_width=layout_metrics.get("scrollWidth"),
            scroll_height=layout_metrics.get("scrollHeight"),
            layout_metrics=layout_metrics,
        )
        capture.viewports.append(vp_capture)

        if is_primary:
            capture.title = page.title() or ""
            capture.status = 200
            html = page.content()
            capture.html = html
            capture.links = self._extract_rendered_links(page, url)
            capture.buttons = self._safe_count(page, "button, [role=button], input[type=submit]")
            capture.forms = self._safe_count(page, "form")
            capture.images_missing_alt = self._safe_count(page, "img:not([alt])")
            if self._axe_script:
                capture.accessibility_violations = self._run_axe(page, url)
            self._wait_for_image_readiness(page)
            capture.broken_assets = collect_broken_assets(page, url, network)
            capture.interaction_issues = probe_non_functional_buttons(page, url)
            capture.network_requests = network
            capture.console_messages = console

    @staticmethod
    def _extract_rendered_links(page, base_url: str) -> List[str]:
        try:
            hrefs = page.evaluate(
                """() => Array.from(document.querySelectorAll('a[href]'))
                .map(a => a.href).filter(Boolean)"""
            ) or []
            return [urljoin(base_url, h) for h in hrefs]
        except Exception:  # noqa: BLE001
            return extract_links(page.content() or "", base_url)

    def _verify_download_url(self, url: str) -> PageCapture:
        """Verify a file URL without treating browser download as a page failure."""
        capture = PageCapture(url=url, is_file_download=True, title="File download")
        try:
            import httpx  # type: ignore

            with httpx.Client(follow_redirects=True, timeout=15.0) as client:
                resp = client.head(url)
                if resp.status_code == 405:
                    resp = client.get(url, headers={"Range": "bytes=0-0"})
                capture.status = resp.status_code
        except Exception as exc:  # noqa: BLE001
            capture.error = str(exc)
        return capture

    def _capture_viewport(
        self,
        url: str,
        report_id: str,
        viewport: Viewport,
        capture: PageCapture,
        is_primary: bool,
    ) -> None:
        context = self._browser.new_context(
            viewport={"width": viewport.width, "height": viewport.height},
            user_agent=USER_AGENT,
        )
        page = context.new_page()

        from .event_bus import emit_scan_event, update_scan_state

        emit_scan_event(
            "viewport_changed",
            f"Switching to {viewport.name} viewport ({viewport.width}x{viewport.height})",
            {"viewport": viewport.name, "width": viewport.width, "height": viewport.height, "url": url},
        )
        update_scan_state(current_viewport=viewport.name, current_action=f"Capturing {viewport.name}")

        network: List[NetworkRequest] = []
        console: List[ConsoleMessage] = []
        request_starts: dict = {}

        def on_request(request) -> None:
            request_starts[id(request)] = time.perf_counter()

        def on_response(response) -> None:
            try:
                start = request_starts.pop(id(response.request), None)
                duration = None
                if start is not None:
                    duration = round((time.perf_counter() - start) * 1000.0, 1)
                network.append(
                    NetworkRequest(
                        url=response.url,
                        method=response.request.method,
                        status=response.status,
                        resource_type=response.request.resource_type,
                        duration_ms=duration,
                    )
                )
            except Exception:  # noqa: BLE001
                pass

        def on_request_failed(request) -> None:
            network.append(
                NetworkRequest(
                    url=request.url,
                    method=request.method,
                    resource_type=request.resource_type,
                    failed=True,
                    error_text=getattr(request.failure, "error_text", None)
                    if request.failure
                    else "request failed",
                )
            )

        def on_console(msg) -> None:
            console.append(
                ConsoleMessage(
                    level=msg.type,
                    text=msg.text,
                    location=str(msg.location.get("url")) if msg.location else None,
                )
            )

        page.on("request", on_request)
        page.on("response", on_response)
        page.on("requestfailed", on_request_failed)
        page.on("console", on_console)
        page.on("pageerror", lambda err: console.append(ConsoleMessage(level="error", text=str(err))))

        start = time.perf_counter()
        response = page.goto(url, wait_until="load", timeout=self._thresholds.nav_timeout_ms)
        if is_primary:
            from .consent_handler import dismiss_cookie_consent

            dismiss_cookie_consent(page)
        try:
            page.wait_for_load_state("networkidle", timeout=3000)
        except Exception:  # noqa: BLE001
            pass
        if is_primary:
            try:
                page.wait_for_response(
                    lambda r: "/api/metrics" in r.url,
                    timeout=self._thresholds.slow_request_ms + 2000,
                )
            except Exception:  # noqa: BLE001
                pass
        load_time_ms = (time.perf_counter() - start) * 1000.0

        try:
            layout_metrics = page.evaluate(LAYOUT_PROBE_JS) or {}
        except Exception as exc:  # noqa: BLE001
            logger.debug("Layout probe failed: %s", exc)

        # Collect element bounding boxes for highlight overlays
        try:
            selectors: list = []
            for el in layout_metrics.get("overflowElements", []):
                if el.get("selector"):
                    selectors.append(el["selector"])
            for clip in layout_metrics.get("clippedText", []):
                if clip.get("selector"):
                    selectors.append(clip["selector"])
            for sel in ("img:not([alt])", "input", "button", "a.social-link", "blockquote.testimonial-quote"):
                selectors.append(sel)
            layout_metrics["elementBoxes"] = collect_element_boxes(page, selectors)
        except Exception as exc:  # noqa: BLE001
            logger.debug("BBox collection failed: %s", exc)

        screenshot_rel = self._save_screenshot(page, url, report_id, viewport)
        if screenshot_rel:
            emit_scan_event(
                "screenshot_taken",
                f"Screenshot captured ({viewport.name})",
                {"screenshot": screenshot_rel, "viewport": viewport.name, "url": url},
            )
            update_scan_state(current_screenshot=screenshot_rel)

        vp_capture = ViewportCapture(
            viewport=viewport.name,
            width=viewport.width,
            height=viewport.height,
            screenshot=screenshot_rel,
            scroll_width=layout_metrics.get("scrollWidth"),
            scroll_height=layout_metrics.get("scrollHeight"),
            layout_metrics=layout_metrics,
        )
        capture.viewports.append(vp_capture)

        if is_primary:
            capture.title = page.title() or ""
            capture.status = response.status if response else None
            capture.load_time_ms = round(load_time_ms, 1)
            capture.network_requests = network
            capture.console_messages = console
            html = page.content()
            capture.html = html
            capture.links = extract_links(html, url)
            capture.buttons = self._safe_count(page, "button, [role=button], input[type=submit]")
            capture.forms = self._safe_count(page, "form")
            capture.images_missing_alt = self._safe_count(page, "img:not([alt])")
            if self._axe_script:
                capture.accessibility_violations = self._run_axe(page, url)
            self._wait_for_image_readiness(page)
            capture.broken_assets = collect_broken_assets(page, url, network)
            capture.interaction_issues = probe_non_functional_buttons(page, url)

        context.close()

    def _save_screenshot(self, page, url: str, report_id: str, viewport: Viewport) -> Optional[str]:
        filename = f"{report_id}_{_slug(url)}_{viewport.name}.png"
        path = self._screenshots_dir / filename
        try:
            page.screenshot(path=str(path), full_page=True)
            return filename
        except Exception as exc:  # noqa: BLE001
            logger.debug("Screenshot failed: %s", exc)
            return None

    def _run_axe(self, page, url: str) -> list:
        try:
            page.add_script_tag(content=self._axe_script)
            results = page.evaluate("async () => await axe.run()")
            return results.get("violations", []) if results else []
        except Exception as exc:  # noqa: BLE001
            logger.debug("axe run failed: %s", exc)
            return []

    def _wait_for_image_readiness(self, page) -> None:
        grace_ms = max(500, int(QC_CONFIG.image_load_grace_ms))
        try:
            page.wait_for_load_state("load", timeout=grace_ms)
        except Exception:  # noqa: BLE001
            pass
        try:
            page.wait_for_load_state("networkidle", timeout=grace_ms)
        except Exception:  # noqa: BLE001
            pass
        try:
            page.evaluate(
                """async (grace) => {
                  const imgs = Array.from(document.querySelectorAll('img[src], img[data-src], img[data-lazy-src]'));
                  const waitOne = (img) => {
                    if (img.complete && img.naturalWidth > 0) return Promise.resolve();
                    return new Promise((resolve) => {
                      let done = false;
                      const finish = () => { if (!done) { done = true; resolve(); } };
                      const timer = setTimeout(finish, grace);
                      img.addEventListener('load', () => { clearTimeout(timer); finish(); }, { once: true });
                      img.addEventListener('error', () => { clearTimeout(timer); finish(); }, { once: true });
                      if (img.decode) {
                        img.decode().then(() => { clearTimeout(timer); finish(); }).catch(() => {});
                      }
                    });
                  };
                  await Promise.race([
                    Promise.all(imgs.map(waitOne)),
                    new Promise((resolve) => setTimeout(resolve, grace)),
                  ]);
                }""",
                grace_ms,
            )
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _safe_count(page, selector: str) -> int:
        try:
            return page.locator(selector).count()
        except Exception:  # noqa: BLE001
            return 0


# --------------------------------------------------------------------------- #
# HTTP fallback implementation
# --------------------------------------------------------------------------- #
class HttpExplorer(Explorer):
    """Lightweight explorer using httpx; no browser required."""

    name = "http"
    rich = False

    def __init__(self, thresholds: Thresholds = THRESHOLDS) -> None:
        self._thresholds = thresholds
        self._client = None
        self.last_html: str = ""

    @staticmethod
    def is_available() -> bool:
        try:
            import httpx  # type: ignore  # noqa: F401
        except Exception:
            return False
        return True

    def start(self) -> None:
        import httpx  # type: ignore

        self._client = httpx.Client(
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
            timeout=self._thresholds.nav_timeout_ms / 1000.0,
        )

    def stop(self) -> None:
        if self._client:
            self._client.close()

    def capture_page(self, url: str, report_id: str) -> PageCapture:
        if is_download_url(url):
            capture = PageCapture(url=url, is_file_download=True, title="File download")
            start = time.perf_counter()
            try:
                response = self._client.head(url)
                if response.status_code == 405:
                    response = self._client.get(url, headers={"Range": "bytes=0-0"})
                capture.status = response.status_code
                capture.load_time_ms = round((time.perf_counter() - start) * 1000.0, 1)
            except Exception as exc:  # noqa: BLE001
                capture.error = str(exc)
            return capture

        capture = PageCapture(url=url)
        start = time.perf_counter()
        try:
            response = self._client.get(url)
        except Exception as exc:  # noqa: BLE001
            capture.error = str(exc)
            capture.network_requests.append(
                NetworkRequest(url=url, failed=True, error_text=str(exc))
            )
            return capture

        load_time_ms = (time.perf_counter() - start) * 1000.0
        html = response.text
        self.last_html = html
        capture.html = html
        capture.status = response.status_code
        capture.load_time_ms = round(load_time_ms, 1)
        capture.network_requests.append(
            NetworkRequest(
                url=url,
                method="GET",
                status=response.status_code,
                resource_type="document",
                duration_ms=round(load_time_ms, 1),
            )
        )
        capture.links = extract_links(html, url)
        capture.title, capture.buttons, capture.forms, capture.images_missing_alt = _parse_html_meta(
            html
        )
        return capture


def _parse_html_meta(html: str) -> tuple[str, int, int, int]:
    try:
        from bs4 import BeautifulSoup  # type: ignore
    except Exception:  # pragma: no cover
        return "", 0, 0, 0
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(strip=True) if soup.title else ""
    buttons = len(soup.find_all("button")) + len(
        soup.find_all("input", attrs={"type": "submit"})
    )
    forms = len(soup.find_all("form"))
    images_missing_alt = sum(1 for img in soup.find_all("img") if not img.has_attr("alt"))
    return title, buttons, forms, images_missing_alt


# --------------------------------------------------------------------------- #
# Factory
# --------------------------------------------------------------------------- #
def create_explorer(prefer_browser: bool = True) -> Explorer:
    """Return the best available explorer back-end."""
    if prefer_browser and PlaywrightExplorer.is_available():
        logger.info("Using Playwright explorer (full fidelity)")
        return PlaywrightExplorer()
    if HttpExplorer.is_available():
        logger.warning("Playwright unavailable - falling back to HTTP explorer")
        return HttpExplorer()
    raise RuntimeError(
        "No explorer back-end available. Install playwright (and browsers) or httpx."
    )
