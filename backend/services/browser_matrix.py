"""Cross-browser and device profile smoke testing.

Device results are primarily derived from exploration captures (desktop/tablet/mobile)
to avoid launching a second Playwright session inside FastAPI worker threads.
Optional extra profiles reuse an existing browser instance when provided.
"""

from __future__ import annotations

import concurrent.futures
from typing import Any, Dict, List, Optional, Tuple

from ..config import QC_CONFIG, USER_AGENT, VIEWPORTS
from ..logging_config import get_logger
from ..models import Finding, FindingType, PageCapture, Severity

logger = get_logger(__name__)

_DEVICE_PROFILES: Dict[str, Dict[str, Any]] = {
    "desktop": {"viewport": {"width": 1440, "height": 900}, "is_mobile": False},
    "iPhone14": {"viewport": {"width": 390, "height": 844}, "is_mobile": True},
    "Pixel7": {"viewport": {"width": 412, "height": 915}, "is_mobile": True},
    "iPad": {"viewport": {"width": 820, "height": 1180}, "is_mobile": True},
    "GalaxyS20": {"viewport": {"width": 360, "height": 800}, "is_mobile": True},
}

# Map exploration viewport names to configured device names
_VIEWPORT_DEVICE_MAP = {
    "desktop": "desktop",
    "tablet": "iPad",
    "mobile": "iPhone14",
}

_BROWSER_ENGINES = {
    "chromium": "chromium",
    "firefox": "firefox",
    "webkit": "webkit",
}

_PLAYWRIGHT_ISOLATION_TIMEOUT_S = 120


def run_browser_matrix(
    seed_url: str,
    pages: List[PageCapture],
    browser=None,
) -> Tuple[List[Dict], List[Finding]]:
    """Smoke-test across configured browsers (skipped when chromium-only)."""
    if QC_CONFIG.browsers == ("chromium",) or len(QC_CONFIG.browsers) <= 1:
        return [{"status": "skipped", "reason": "chromium-only — covered by main exploration"}], []

    try:
        return _run_in_playwright_thread(_browser_matrix_playwright, seed_url, pages)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Browser matrix skipped: %s", exc)
        return [{"status": "skipped", "reason": str(exc)}], []


def run_device_matrix(
    seed_url: str,
    pages: Optional[List[PageCapture]] = None,
    browser=None,
) -> Tuple[List[Dict], List[Finding]]:
    """Build device matrix from exploration captures; optional extra profiles via browser."""
    pages = pages or []
    results, findings = _device_matrix_from_pages(pages, seed_url)

    # Extra configured devices not covered by exploration viewports
    covered = {r.get("device") for r in results}
    extra_devices = [d for d in QC_CONFIG.devices if d not in covered and d in _DEVICE_PROFILES]

    if extra_devices and browser is not None:
        for device_name in extra_devices:
            profile = _DEVICE_PROFILES[device_name]
            try:
                entry = _smoke_device(browser, device_name, seed_url, profile)
                results.append(entry)
                findings.extend(_overflow_finding(entry, seed_url))
            except Exception as exc:  # noqa: BLE001
                logger.debug("Device profile %s failed: %s", device_name, exc)
                results.append({"device": device_name, "url": seed_url, "status": "skipped", "reason": str(exc)})
    elif extra_devices and not browser:
        for device_name in extra_devices:
            results.append({
                "device": device_name,
                "url": seed_url,
                "status": "skipped",
                "reason": "No browser session available for extra device profiles",
            })

    if not results:
        return [{"status": "skipped", "reason": "no pages captured"}], []

    return results, findings


def _device_matrix_from_pages(
    pages: List[PageCapture], seed_url: str
) -> Tuple[List[Dict], List[Finding]]:
    """Derive device results from multi-viewport exploration (no new Playwright)."""
    results: List[Dict] = []
    findings: List[Finding] = []

    for page in pages:
        for vp in page.viewports:
            device_name = _VIEWPORT_DEVICE_MAP.get(vp.viewport, vp.viewport)
            if not any(d == device_name or d == vp.viewport for d in QC_CONFIG.devices):
                if device_name not in QC_CONFIG.devices and vp.viewport not in QC_CONFIG.devices:
                    continue

            lm = vp.layout_metrics or {}
            scroll_w = lm.get("scrollWidth") or vp.scroll_width or vp.width
            view_w = lm.get("viewportWidth") or vp.width
            overflow = bool(scroll_w and view_w and scroll_w > view_w + 4)

            entry = {
                "device": device_name,
                "viewport_name": vp.viewport,
                "url": page.url,
                "status": "passed",
                "horizontal_overflow": overflow,
                "viewport": {"width": vp.width, "height": vp.height},
                "source": "exploration_capture",
            }
            results.append(entry)
            # Overflow is reported by layout analysis during exploration — avoid duplicate device findings.

    return results, findings


def _overflow_finding(entry: Dict[str, Any], seed_url: str) -> List[Finding]:
    """Device matrix no longer emits overflow findings (handled by layout probe)."""
    return []


def _browser_matrix_playwright(seed_url: str, pages: List[PageCapture]) -> Tuple[List[Dict], List[Finding]]:
    from playwright.sync_api import sync_playwright  # type: ignore

    results: List[Dict] = []
    findings: List[Finding] = []

    important_urls = [seed_url]
    for p in pages[:3]:
        if p.url not in important_urls:
            important_urls.append(p.url)

    with sync_playwright() as pw:
        for browser_name in QC_CONFIG.browsers:
            engine = _BROWSER_ENGINES.get(browser_name)
            if not engine:
                continue
            try:
                launcher = getattr(pw, engine)
                browser = launcher.launch(headless=True)
            except Exception as exc:  # noqa: BLE001
                results.append({
                    "browser": browser_name,
                    "status": "skipped",
                    "reason": str(exc),
                    "install_hint": "python -m playwright install",
                })
                continue

            for url in important_urls[:2]:
                entry = _smoke_browser(browser, browser_name, url)
                results.append(entry)
                if entry.get("status") == "failed":
                    findings.append(
                        Finding(
                            type=FindingType.FUNCTIONAL,
                            severity=Severity.HIGH,
                            title=f"Browser-specific failure ({browser_name})",
                            description=entry.get("error", f"Page failed in {browser_name}"),
                            recommendation=f"Issue appears in {browser_name} only — test cross-browser compatibility.",
                            page_url=url,
                            evidence=entry,
                            qc_priority="P1",
                        )
                    )
            browser.close()

    return results, findings


def _run_in_playwright_thread(func, *args):
    """Run Playwright sync API in an isolated thread (avoids asyncio loop conflict)."""
    with concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="qa-pw") as pool:
        future = pool.submit(func, *args)
        return future.result(timeout=_PLAYWRIGHT_ISOLATION_TIMEOUT_S)


def _smoke_browser(browser, browser_name: str, url: str) -> Dict[str, Any]:
    vp = VIEWPORTS[0]
    ctx = browser.new_context(viewport={"width": vp.width, "height": vp.height}, user_agent=USER_AGENT)
    page = ctx.new_page()
    try:
        response = page.goto(url, wait_until="load", timeout=30000)
        status = response.status if response else None
        title = page.title()
        return {
            "browser": browser_name,
            "url": url,
            "status": "passed" if status and status < 400 else "failed",
            "http_status": status,
            "title": title,
        }
    except Exception as exc:  # noqa: BLE001
        return {"browser": browser_name, "url": url, "status": "failed", "error": str(exc)}
    finally:
        ctx.close()


def _smoke_device(browser, device_name: str, url: str, profile: Dict) -> Dict[str, Any]:
    ctx = browser.new_context(
        viewport=profile["viewport"],
        user_agent=USER_AGENT,
        is_mobile=profile.get("is_mobile", False),
    )
    page = ctx.new_page()
    try:
        page.goto(url, wait_until="load", timeout=30000)
        metrics = page.evaluate(
            "() => ({ scrollWidth: document.documentElement.scrollWidth, "
            "viewportWidth: window.innerWidth })"
        )
        overflow = metrics.get("scrollWidth", 0) > metrics.get("viewportWidth", 0) + 4
        return {
            "device": device_name,
            "url": url,
            "status": "passed",
            "horizontal_overflow": overflow,
            "viewport": profile["viewport"],
            "source": "live_profile",
        }
    except Exception as exc:  # noqa: BLE001
        return {"device": device_name, "url": url, "status": "failed", "error": str(exc)}
    finally:
        ctx.close()
