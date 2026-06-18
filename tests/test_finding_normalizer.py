"""Tests for finding normalization and deduplication."""

from backend.models import Finding, FindingType, PageCapture, Severity
from backend.services.finding_normalizer import (
    is_false_positive_overlap,
    normalize_findings,
)
from backend.services import visual_analyzer


def _finding(**kwargs) -> Finding:
    defaults = {
        "type": FindingType.ACCESSIBILITY,
        "severity": Severity.MEDIUM,
        "title": "Issue",
        "description": "desc",
    }
    defaults.update(kwargs)
    return Finding(**defaults)


def test_console_error_deduplication_across_pages():
    msg = "NexusFlow analytics bootstrap failed: telemetry module unavailable"
    raw = [
        _finding(
            type=FindingType.CONSOLE,
            severity=Severity.HIGH,
            title="JavaScript console error",
            description=msg,
            page_url="http://127.0.0.1:5173/",
            evidence={"location": "main.tsx:10"},
        ),
        _finding(
            type=FindingType.CONSOLE,
            severity=Severity.HIGH,
            title="JavaScript console error",
            description=msg,
            page_url="http://127.0.0.1:5173/products",
            evidence={"location": "main.tsx:10"},
        ),
        _finding(
            type=FindingType.CONSOLE,
            severity=Severity.HIGH,
            title="JavaScript console error",
            description=msg,
            page_url="http://127.0.0.1:5173/pricing",
            evidence={"location": "main.tsx:10"},
        ),
        _finding(
            type=FindingType.CONSOLE,
            severity=Severity.HIGH,
            title="JavaScript console error",
            description=msg,
            page_url="http://127.0.0.1:5173/contact",
            evidence={"location": "main.tsx:10"},
        ),
    ]
    result = normalize_findings(raw)
    assert result["raw_observation_count"] == 4
    assert result["unique_finding_count"] == 1
    assert result["suppressed_count"] == 3
    unique = result["unique_findings"][0]
    assert unique.occurrences == 4
    assert len(unique.affected_pages) == 4
    assert "4 pages" in unique.description


def test_missing_lang_global_deduplication():
    raw = [
        _finding(
            title="Missing document language",
            description="The <html> element has no lang attribute.",
            page_url="http://127.0.0.1:5173/",
        ),
        _finding(
            title="Missing document language",
            description="The <html> element has no lang attribute.",
            page_url="http://127.0.0.1:5173/products",
        ),
        _finding(
            title="Missing document language",
            description="The <html> element has no lang attribute.",
            page_url="http://127.0.0.1:5173/pricing",
        ),
    ]
    result = normalize_findings(raw)
    assert result["unique_finding_count"] == 1
    assert result["unique_findings"][0].occurrences == 3
    assert len(result["unique_findings"][0].affected_pages) == 3


def test_repeated_social_link_deduplication():
    raw = [
        _finding(
            title="Interactive element missing accessible name",
            description="A <a> has no text or aria-label.",
            selector="a.social-link",
            page_url="http://127.0.0.1:5173/",
        ),
        _finding(
            title="Interactive element missing accessible name",
            description="A <a> has no text or aria-label.",
            selector="a.social-link",
            page_url="http://127.0.0.1:5173/products",
        ),
        _finding(
            title="Interactive element missing accessible name",
            description="A <a> has no text or aria-label.",
            selector="a.social-link",
            page_url="http://127.0.0.1:5173/pricing",
        ),
    ]
    result = normalize_findings(raw)
    assert result["unique_finding_count"] == 1
    unique = result["unique_findings"][0]
    assert "Footer social links" in unique.title
    assert unique.occurrences == 3


def test_responsive_overflow_viewport_grouping():
    raw = [
        _finding(
            type=FindingType.RESPONSIVE,
            title="Element extends beyond viewport",
            description="Element 'div.marquee-track' extends to 720px (viewport 390px).",
            selector="div.marquee-track",
            page_url="http://127.0.0.1:5173/products",
            viewport="mobile",
            evidence={"selector": "div.marquee-track", "right": 720},
        ),
        _finding(
            type=FindingType.RESPONSIVE,
            title="Element extends beyond viewport",
            description="Element 'div.marquee-track' extends to 720px (viewport 768px).",
            selector="div.marquee-track",
            page_url="http://127.0.0.1:5173/products",
            viewport="tablet",
            evidence={"selector": "div.marquee-track", "right": 720},
        ),
        _finding(
            type=FindingType.RESPONSIVE,
            title="Element extends beyond viewport",
            description="Element 'div.marquee-track' extends to 720px (viewport 1440px).",
            selector="div.marquee-track",
            page_url="http://127.0.0.1:5173/products",
            viewport="desktop",
            evidence={"selector": "div.marquee-track", "right": 720},
        ),
    ]
    result = normalize_findings(raw)
    assert result["unique_finding_count"] == 1
    unique = result["unique_findings"][0]
    assert "Responsive overflow" in unique.title
    assert "div.marquee-track" in unique.title
    assert set(unique.affected_viewports) == {"mobile", "tablet", "desktop"}
    assert unique.occurrences == 3


def test_404_secondary_suppression():
    page_404 = PageCapture(url="http://127.0.0.1:5173/checkout", status=404)
    primary = _finding(
        type=FindingType.NETWORK,
        severity=Severity.HIGH,
        title="Page returned HTTP 404",
        description="The page responded with status 404.",
        page_url="http://127.0.0.1:5173/checkout",
    )
    secondary = [
        _finding(
            title="Missing document language",
            page_url="http://127.0.0.1:5173/checkout",
        ),
        _finding(
            title="Missing page title",
            type=FindingType.FUNCTIONAL,
            severity=Severity.LOW,
            page_url="http://127.0.0.1:5173/checkout",
        ),
        _finding(
            title="Image missing alt text",
            page_url="http://127.0.0.1:5173/checkout",
        ),
        _finding(
            type=FindingType.CONSOLE,
            severity=Severity.HIGH,
            title="JavaScript console error",
            description="Failed to load resource: 404 Not Found",
            page_url="http://127.0.0.1:5173/checkout",
        ),
    ]
    home_issue = _finding(
        title="Missing document language",
        page_url="http://127.0.0.1:5173/",
    )
    raw = [primary, *secondary, home_issue]
    result = normalize_findings(raw, pages=[page_404])
    titles = {f.title for f in result["unique_findings"]}
    assert "Page returned HTTP 404" in titles
    assert "Missing document language" in titles
    assert result["unique_finding_count"] == 2
    assert result["suppressed_count"] >= 3
    primary_out = next(f for f in result["unique_findings"] if "404" in f.title)
    assert len(primary_out.related_findings) >= 3


def test_parent_child_overlap_suppressed():
    assert is_false_positive_overlap("div#root", "header.site-header", {"overlapX": 200, "overlapY": 40})
    assert is_false_positive_overlap("section.hero", "h2.section-title", {"overlapX": 120, "overlapY": 30})
    assert is_false_positive_overlap("div.container", "article.card", {"overlapX": 80, "overlapY": 50})


def test_true_sibling_overlap_when_subjective_enabled(monkeypatch):
    from dataclasses import replace

    from backend.config import QC_CONFIG
    from backend.services import visual_analyzer as va

    monkeypatch.setattr(va, "QC_CONFIG", replace(QC_CONFIG, enable_subjective_layout=True))
    assert not is_false_positive_overlap("div.sidebar", "div.content", {"overlapX": 60, "overlapY": 40})
    metrics = {
        "viewportWidth": 1440,
        "scrollWidth": 1440,
        "overflowElements": [],
        "verticalGaps": [],
        "overlaps": [{"a": "div.sidebar", "b": "div.content", "overlapX": 60, "overlapY": 40}],
    }
    findings = visual_analyzer.analyze_layout_metrics(metrics, "http://x", "desktop")
    assert any(f.title == "Overlapping content blocks" for f in findings)


def test_parent_child_overlap_not_reported_by_visual_analyzer():
    metrics = {
        "viewportWidth": 1440,
        "scrollWidth": 1440,
        "overflowElements": [],
        "verticalGaps": [],
        "overlaps": [{"a": "div#root", "b": "header.site-header", "overlapX": 200, "overlapY": 40}],
    }
    findings = visual_analyzer.analyze_layout_metrics(metrics, "http://x", "desktop")
    assert not any(f.title == "Overlapping content blocks" for f in findings)


def test_horizontal_overflow_not_suppressed():
    metrics = {
        "viewportWidth": 390,
        "scrollWidth": 720,
        "overflowElements": [
            {"selector": "div.marquee-track", "right": 720, "left": 0, "width": 720, "height": 48},
        ],
        "verticalGaps": [],
    }
    findings = visual_analyzer.analyze_layout_metrics(metrics, "http://x/products", "mobile")
    assert any(f.title == "Horizontal overflow on page" for f in findings)
    assert any(f.title == "Element extends beyond viewport" for f in findings)


def test_raw_vs_unique_count_correctness():
    raw = [
        _finding(title="Missing document language", page_url="http://x/a"),
        _finding(title="Missing document language", page_url="http://x/b"),
        _finding(
            type=FindingType.RESPONSIVE,
            title="Element extends beyond viewport",
            description="overflow",
            selector="div.marquee-track",
            page_url="http://x/products",
            viewport="mobile",
        ),
        _finding(
            type=FindingType.RESPONSIVE,
            title="Element extends beyond viewport",
            description="overflow",
            selector="div.marquee-track",
            page_url="http://x/products",
            viewport="desktop",
        ),
    ]
    result = normalize_findings(raw)
    assert result["raw_observation_count"] == 4
    assert result["unique_finding_count"] == 2
    assert result["suppressed_count"] == 2


def test_child_overflow_suppressed_under_parent():
    parent = _finding(
        type=FindingType.RESPONSIVE,
        title="Element extends beyond viewport",
        description="Element 'div.marquee-track' extends to 720px (viewport 390px).",
        selector="div.marquee-track",
        page_url="http://127.0.0.1:5173/products",
        viewport="mobile",
    )
    child = _finding(
        type=FindingType.RESPONSIVE,
        title="Element extends beyond viewport",
        description="Element 'span' extends to 720px (viewport 390px).",
        selector="span",
        page_url="http://127.0.0.1:5173/products",
        viewport="mobile",
    )
    result = normalize_findings([parent, child])
    assert result["unique_finding_count"] == 1
    unique = result["unique_findings"][0]
    assert unique.selector == "div.marquee-track"
    assert child.id in unique.related_findings
    assert result["suppressed_count"] >= 1


def test_sibling_overflow_both_kept():
    a = _finding(
        type=FindingType.RESPONSIVE,
        title="Element extends beyond viewport",
        description="overflow a",
        selector="div.sidebar",
        page_url="http://x",
        viewport="mobile",
    )
    b = _finding(
        type=FindingType.RESPONSIVE,
        title="Element extends beyond viewport",
        description="overflow b",
        selector="div.content",
        page_url="http://x",
        viewport="mobile",
    )
    result = normalize_findings([a, b])
    assert result["unique_finding_count"] == 2
