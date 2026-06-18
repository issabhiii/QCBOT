"""URL classification helpers for crawling and QA rules."""

from __future__ import annotations

from urllib.parse import urlparse

# Extensions that trigger downloads or non-HTML content — not crawlable as pages.
_DOWNLOAD_EXTENSIONS = frozenset(
    {
        ".pdf",
        ".doc",
        ".docx",
        ".xls",
        ".xlsx",
        ".ppt",
        ".pptx",
        ".zip",
        ".rar",
        ".7z",
        ".tar",
        ".gz",
        ".csv",
        ".exe",
        ".dmg",
        ".apk",
        ".mp3",
        ".mp4",
        ".wav",
        ".avi",
        ".mov",
        ".webm",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".svg",
        ".webp",
        ".ico",
        ".woff",
        ".woff2",
        ".ttf",
        ".eot",
    }
)

_PLAYWRIGHT_DOWNLOAD_ERRORS = (
    "download is starting",
    "net::err_aborted",  # often accompanies cancelled navigation for downloads
)


def is_download_url(url: str) -> bool:
    """Return True if the URL points at a file download, not an HTML page."""
    path = urlparse(url).path.lower()
    for ext in _DOWNLOAD_EXTENSIONS:
        if path.endswith(ext):
            return True
    return False


def is_crawlable_url(url: str) -> bool:
    """Return True if the URL should be visited as a web page during a crawl."""
    if not url.startswith(("http://", "https://")):
        return False
    return not is_download_url(url)


def is_download_navigation_error(message: str) -> bool:
    """Return True when Playwright failed because the browser started a download."""
    if not message:
        return False
    lower = message.lower()
    return any(marker in lower for marker in _PLAYWRIGHT_DOWNLOAD_ERRORS)
