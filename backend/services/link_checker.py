"""Broken link detection with safe HEAD/GET fallback."""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import urljoin, urlparse

from ..logging_config import get_logger
from ..models import Finding, FindingType, PageCapture, Severity
from ..services.failure_recording import build_failure_recording
from ..services.spa_navigation import canonical_seed, is_in_app_scope
from ..services.url_filters import is_download_url

logger = get_logger(__name__)

_SOCIAL_HOSTS = frozenset(
    {"linkedin.com", "twitter.com", "x.com", "facebook.com", "instagram.com", "github.com", "youtube.com"}
)


def check_broken_links(
    pages: List[PageCapture],
    seed_url: str,
) -> List[Finding]:
    """Detect broken internal and external links across captured pages."""
    try:
        import httpx  # type: ignore
    except Exception:  # pragma: no cover
        return []

    findings: List[Finding] = []
    checked: Set[Tuple[str, str]] = set()  # (source_page, link)

    with httpx.Client(follow_redirects=True, timeout=10.0) as client:
        for page in pages:
            if page.is_file_download or page.error:
                continue
            for link in page.links[:80]:
                if not link.startswith(("http://", "https://")):
                    continue
                if link.startswith(("#", "mailto:", "tel:", "javascript:")):
                    continue
                if is_download_url(link):
                    continue
                key = (page.url, link)
                if key in checked:
                    continue
                checked.add(key)

                status = _probe_link(client, link)
                if status is None or status < 400:
                    continue

                severity = _link_severity(link, seed_url, status)
                is_internal = is_in_app_scope(seed_url, link)
                findings.append(
                    Finding(
                        type=FindingType.NETWORK,
                        severity=severity,
                        title="Broken link",
                        description=(
                            f"Link from {page.url} returned HTTP {status}: {link}"
                        ),
                        recommendation="Fix the href or restore the target page.",
                        page_url=page.url,
                        evidence={
                            "url": link,
                            "status": status,
                            "internal": is_internal,
                        },
                        qc_priority="P0",
                        failure_recording=build_failure_recording(
                            page_url=page.url,
                            steps=[f"HEAD/GET {link}"],
                            network_context=page.network_requests,
                            console_context=page.console_messages,
                        ),
                    )
                )
    return findings


def _probe_link(client, url: str) -> Optional[int]:
    try:
        resp = client.head(url)
        if resp.status_code == 405:
            resp = client.get(url, headers={"Range": "bytes=0-0"})
        return resp.status_code
    except Exception:  # noqa: BLE001
        return None


def _link_severity(link: str, seed_url: str, status: int) -> Severity:
    host = (urlparse(link).netloc or "").lower().lstrip("www.")
    if is_in_app_scope(seed_url, link):
        return Severity.HIGH if status >= 500 else Severity.HIGH
    if any(s in host for s in _SOCIAL_HOSTS):
        return Severity.LOW
    return Severity.MEDIUM
