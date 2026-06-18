"""Dismiss cookie/consent banners before QA analysis."""

from __future__ import annotations

import re

from ..logging_config import get_logger

logger = get_logger(__name__)

_CONSENT_TEXT_PATTERNS = (
    r"accept\s*all",
    r"accept\s*cookies?",
    r"allow\s*cookies?",
    r"allow\s*all",
    r"i\s*agree",
    r"agree\s*and\s*continue",
    r"got\s*it",
    r"continue",
    r"ok",
    r"accept",
)

_CONSENT_SELECTORS = (
    "#onetrust-accept-btn-handler",
    ".onetrust-accept-btn-handler",
    "#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll",
    ".cookie-accept",
    ".accept-cookies",
    "[data-testid='cookie-accept']",
    "[aria-label*='Accept' i]",
    "button.accept",
)


def dismiss_cookie_consent(page, settle_ms: int = 600) -> bool:
    """Click a consent/accept control if visible. Returns True if dismissed."""
    dismissed = False

    for selector in _CONSENT_SELECTORS:
        try:
            locator = page.locator(selector).first
            if locator.count() == 0:
                continue
            if not locator.is_visible(timeout=400):
                continue
            locator.click(timeout=2000)
            page.wait_for_timeout(settle_ms)
            logger.debug("Dismissed consent via selector: %s", selector)
            dismissed = True
            break
        except Exception:  # noqa: BLE001
            continue

    if not dismissed:
        dismissed = _click_consent_by_text(page, settle_ms)

    if dismissed:
        _wait_for_dom_stable(page)

    return dismissed


def _click_consent_by_text(page, settle_ms: int) -> bool:
    for pattern in _CONSENT_TEXT_PATTERNS:
        try:
            btn = page.get_by_role("button", name=re.compile(pattern, re.I)).first
            if btn.count() == 0:
                continue
            if not btn.is_visible(timeout=300):
                continue
            btn.click(timeout=2000)
            page.wait_for_timeout(settle_ms)
            logger.debug("Dismissed consent via button text pattern: %s", pattern)
            return True
        except Exception:  # noqa: BLE001
            continue
    return False


def _wait_for_dom_stable(page) -> None:
    try:
        page.wait_for_load_state("networkidle", timeout=3000)
    except Exception:  # noqa: BLE001
        pass
    try:
        page.wait_for_timeout(400)
    except Exception:  # noqa: BLE001
        pass
