"""Tests for SPA navigation helpers and scoped exploration."""

from backend.agents.exploration_agent import ExplorationAgent
from backend.agents.testing_agent import TestingAgent
from backend.models import PageCapture, Severity
from backend.services.spa_navigation import (
    app_path_prefix,
    canonical_seed,
    is_github_pages_host,
    is_in_app_scope,
    is_same_origin,
    normalize_app_url,
)


def test_canonical_seed_preserves_subpath():
    assert canonical_seed("https://issabhiii.github.io/ooredoo-bad-website/") == (
        "https://issabhiii.github.io/ooredoo-bad-website/"
    )
    assert canonical_seed("https://example.com/app/#/home") == "https://example.com/app/"


def test_app_path_prefix_for_github_pages():
    assert app_path_prefix("https://issabhiii.github.io/ooredoo-bad-website/") == (
        "/ooredoo-bad-website/"
    )


def test_in_app_scope_rejects_domain_root_drift():
    seed = "https://issabhiii.github.io/ooredoo-bad-website/"
    assert is_in_app_scope(seed, seed)
    assert is_in_app_scope(seed, "https://issabhiii.github.io/ooredoo-bad-website/products")
    assert not is_in_app_scope(seed, "https://issabhiii.github.io/")
    assert not is_in_app_scope(seed, "https://issabhiii.github.io/pricing")


def test_is_same_origin_checks_host_only():
    seed = "https://issabhiii.github.io/ooredoo-bad-website/"
    assert is_same_origin(seed, "https://issabhiii.github.io/other-app/")
    assert not is_same_origin(seed, "https://example.com/ooredoo-bad-website/")


def test_normalize_app_url_trailing_slash_only():
    assert normalize_app_url("https://issabhiii.github.io/ooredoo-bad-website/") == (
        "https://issabhiii.github.io/ooredoo-bad-website"
    )


def test_github_pages_host_detection():
    assert is_github_pages_host("https://user.github.io/app/")
    assert not is_github_pages_host("https://example.com/")


def test_click_discovered_404_not_flagged_as_broken_page():
    page = PageCapture(url="https://x.github.io/app/products", status=404, discovered_via="click")
    findings = TestingAgent().run([page])
    assert not any(f.title.startswith("Page returned HTTP") for f in findings)


def test_direct_404_still_flagged():
    page = PageCapture(url="http://x", status=404, discovered_via="direct")
    findings = TestingAgent().run([page])
    assert any(f.title == "Page returned HTTP 404" for f in findings)


def test_deeplink_not_reported_in_production_run():
    """Deep-link issues are developer appendix only — not surfaced in standard page run."""
    page = PageCapture(
        url="https://x.github.io/app/products",
        status=200,
        discovered_via="click",
        deeplink_supported=False,
    )
    findings = TestingAgent().run([page])
    titles = [f.title for f in findings]
    assert "Direct URL refresh/deep-linking not supported" not in titles
    assert not any(f.title.startswith("Page returned HTTP") for f in findings)


def test_deeplink_available_as_developer_appendix():
    page = PageCapture(
        url="https://x.github.io/app/products",
        status=200,
        discovered_via="click",
        deeplink_supported=False,
    )
    appendix = TestingAgent()._deeplink(page)
    assert appendix
    assert appendix[0].evidence.get("developer_appendix") is True


class _ScopedHttpExplorer:
    """Minimal explorer stub for scoped HTTP crawl tests."""

    name = "http"
    rich = False

    def __enter__(self):
        self.captured: list[str] = []
        return self

    def __exit__(self, *exc):
        return None

    def capture_page(self, url: str, report_id: str) -> PageCapture:
        from backend.services.playwright_service import extract_links

        self.captured.append(url)
        html = {
            "https://issabhiii.github.io/ooredoo-bad-website/": (
                '<a href="/ooredoo-bad-website/products">Products</a>'
                '<a href="/pricing">Pricing</a>'
            ),
            "https://issabhiii.github.io/ooredoo-bad-website/products": "<a href='/'>Home</a>",
        }.get(url, "")
        capture = PageCapture(url=url, status=200, html=html)
        capture.links = extract_links(html, url)
        return capture


def test_http_exploration_stays_within_app_scope():
    seed = "https://issabhiii.github.io/ooredoo-bad-website/"
    agent = ExplorationAgent(explorer_factory=_ScopedHttpExplorer)
    captures = agent.explore(seed, "scope-test")
    urls = [c.url for c in captures]
    assert seed in urls
    assert "https://issabhiii.github.io/ooredoo-bad-website/products" in urls
    assert "https://issabhiii.github.io/pricing" not in urls
