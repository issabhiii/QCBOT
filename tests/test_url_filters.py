"""Tests for URL crawl/download classification."""

from backend.services.url_filters import (
    is_crawlable_url,
    is_download_navigation_error,
    is_download_url,
)


def test_pdf_is_download():
    assert is_download_url("https://www.abhis.app/Abhinav%20Jain-Resume.pdf")
    assert not is_crawlable_url("https://www.abhis.app/Abhinav%20Jain-Resume.pdf")


def test_html_is_crawlable():
    assert is_crawlable_url("https://www.abhis.app/")
    assert is_crawlable_url("https://www.abhis.app/about")


def test_playwright_download_error_detected():
    msg = 'Page.goto: Download is starting Call log: - navigating to "https://x.com/a.pdf"'
    assert is_download_navigation_error(msg)


def test_real_errors_not_download():
    assert not is_download_navigation_error("net::ERR_CONNECTION_REFUSED")
