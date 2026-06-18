"""Tests for broken asset detection."""

from backend.agents.testing_agent import TestingAgent
from backend.models import FindingType, PageCapture, Severity
from backend.services.asset_validator import _is_verifiable_asset_url, _normalize_asset_url


def test_broken_img_src_reported():
    page = PageCapture(
        url="http://127.0.0.1:5173/products",
        status=200,
        broken_assets=[
            {
                "url": "http://127.0.0.1:5173/assets/feature-analytics.jpg",
                "selector": "img.products-shot",
                "kind": "img",
                "reason": "request failed and image not rendered",
                "verified_broken": True,
                "naturalWidth": 0,
            }
        ],
    )
    findings = TestingAgent().run([page])
    broken = [f for f in findings if f.title == "Broken image asset"]
    assert broken
    assert broken[0].severity == Severity.HIGH
    assert "feature-analytics.jpg" in broken[0].description


def test_broken_css_background_not_reported_without_verification():
    """Background images are not reported — only verified broken <img> elements."""
    page = PageCapture(
        url="http://127.0.0.1:5173/",
        status=200,
        broken_assets=[
            {
                "url": "http://127.0.0.1:5173/assets/missing-bg.png",
                "selector": "div.hero",
                "kind": "background",
                "reason": "background image unreachable (HTTP 404)",
                "status": 404,
            }
        ],
    )
    findings = TestingAgent().run([page])
    broken = [f for f in findings if f.title == "Broken image asset"]
    assert not broken


def test_normalize_asset_url_relative():
    assert _normalize_asset_url("/assets/x.jpg", "http://127.0.0.1:5173/products") == (
        "http://127.0.0.1:5173/assets/x.jpg"
    )


def test_verifiable_asset_url():
    assert _is_verifiable_asset_url("http://x/assets/feature-analytics.jpg")
    assert not _is_verifiable_asset_url("data:image/png;base64,abc")


def test_broken_assets_spatial_suppression():
    page = PageCapture(
        url="http://127.0.0.1:5173/products",
        status=200,
        broken_assets=[
            {
                "url": "http://127.0.0.1:5173/assets/one.jpg",
                "selector": "img.a",
                "kind": "img",
                "reason": "request failed and image not rendered",
                "verified_broken": True,
                "naturalWidth": 0,
                "bbox": {"x": 100, "y": 120, "width": 120, "height": 100},
            },
            {
                "url": "http://127.0.0.1:5173/assets/two.jpg",
                "selector": "img.b",
                "kind": "img",
                "reason": "request failed and image not rendered",
                "verified_broken": True,
                "naturalWidth": 0,
                "bbox": {"x": 130, "y": 150, "width": 120, "height": 100},
            },
        ],
    )
    findings = TestingAgent().run([page])
    broken = [f for f in findings if f.title == "Broken image asset"]
    assert len(broken) == 1
