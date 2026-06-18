"""Filter non-user-facing network noise from production reports."""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urlparse

# Analytics, tracking, and telemetry — frequently fail in headless/automation.
_ANALYTICS_HOSTS = (
    "google-analytics.com",
    "analytics.google.com",
    "googletagmanager.com",
    "googleadservices.com",
    "doubleclick.net",
    "facebook.com/tr",
    "connect.facebook.net",
    "hotjar.com",
    "segment.io",
    "segment.com",
    "mixpanel.com",
    "amplitude.com",
    "fullstory.com",
    "clarity.ms",
    "mouseflow.com",
    "heap.io",
    "newrelic.com",
    "nr-data.net",
    "sentry.io",
    "bugsnag.com",
    "datadoghq.com",
    "launchdarkly.com",
    "optimizely.com",
    "crazyegg.com",
    "linkedin.com/px",
    "twitter.com/i/",
    "tiktok.com/i18n",
    "snapchat.com",
    "pinterest.com",
    "adtrafficquality.google",
    "google.com/pagead",
    "google.com/ccm",
)

_ANALYTICS_PATH_MARKERS = (
    "/collect",
    "/g/collect",
    "/gtag/",
    "/gtm.js",
    "/analytics",
    "/pixel",
    "/beacon",
    "/telemetry",
    "/track",
    "/tracking",
    "/metrics",
    "/events",
    "/impression",
)

_USER_API_MARKERS = (
    "/api/login",
    "/api/auth",
    "/api/checkout",
    "/api/cart",
    "/api/search",
    "/api/products",
    "/api/product",
    "/api/order",
    "/api/payment",
    "/api/submit",
    "/api/form",
    "/api/user",
    "/api/account",
    "/graphql",
)


def is_analytics_or_tracking_url(url: str) -> bool:
    """Return True for analytics/tracking requests that should not be reported."""
    if not url:
        return False
    lower = url.lower()
    parsed = urlparse(lower)
    host = parsed.netloc or ""
    path = parsed.path or ""

    if any(marker in host for marker in _ANALYTICS_HOSTS):
        return True
    if any(marker in lower for marker in _ANALYTICS_PATH_MARKERS):
        return True
    if re.search(r"\b(utm_|tid=|gtm=|gclid=|fbclid=)", lower):
        if "collect" in path or "pixel" in path or "beacon" in path:
            return True
    return False


def is_user_facing_api(url: str) -> bool:
    """Return True when a failed request likely affects a user journey."""
    if not url:
        return False
    lower = url.lower()
    if is_analytics_or_tracking_url(lower):
        return False
    if any(marker in lower for marker in _USER_API_MARKERS):
        return True
    parsed = urlparse(lower)
    path = parsed.path or ""
    if "/api/" in path and not is_analytics_or_tracking_url(lower):
        return True
    return False


def should_report_failed_request(url: str, resource_type: Optional[str] = None) -> bool:
    """Only report failed requests that affect user-facing functionality."""
    if is_analytics_or_tracking_url(url):
        return False
    rt = (resource_type or "").lower()
    if rt in ("document", "xhr", "fetch", "websocket"):
        return True
    if is_user_facing_api(url):
        return True
    if rt == "image":
        return True  # verified separately via DOM naturalWidth check
    if rt in ("stylesheet", "script", "font"):
        return False  # asset issues handled by broken-asset validator
    return False


def should_report_http_error(url: str, status: int, resource_type: Optional[str] = None) -> bool:
    """Filter HTTP error reporting to user-facing resources."""
    if is_analytics_or_tracking_url(url):
        return False
    rt = (resource_type or "").lower()
    if rt == "document":
        return True
    if rt in ("xhr", "fetch") and is_user_facing_api(url):
        return True
    if rt == "image":
        return True
    return False
