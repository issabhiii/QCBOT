"""Tests for network noise filtering."""

from backend.services.network_filters import (
    is_analytics_or_tracking_url,
    should_report_failed_request,
)


def test_google_analytics_filtered():
    url = "https://analytics.google.com/g/collect?v=2&tid=G-ABC"
    assert is_analytics_or_tracking_url(url)
    assert not should_report_failed_request(url, "xhr")


def test_user_api_reported():
    url = "https://example.com/api/checkout"
    assert not is_analytics_or_tracking_url(url)
    assert should_report_failed_request(url, "fetch")
