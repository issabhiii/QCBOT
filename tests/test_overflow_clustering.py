"""Tests for cross-page overflow clustering."""

from backend.models import Finding, FindingType, PageCapture, Severity
from backend.services.finding_normalizer import normalize_findings


def test_horizontal_overflow_clustered_across_pages():
    raw = [
        Finding(
            type=FindingType.LAYOUT,
            severity=Severity.HIGH,
            title="Horizontal overflow on page",
            description="Page content is 401px wide but viewport is 390px.",
            page_url="http://example.com/page-a",
            viewport="mobile",
            evidence={"scroll_width": 401, "viewport_width": 390, "overflow_px": 11},
        ),
        Finding(
            type=FindingType.LAYOUT,
            severity=Severity.HIGH,
            title="Horizontal overflow on page",
            description="Page content is 416px wide but viewport is 390px.",
            page_url="http://example.com/page-b",
            viewport="mobile",
            evidence={"scroll_width": 416, "viewport_width": 390, "overflow_px": 26},
        ),
        Finding(
            type=FindingType.LAYOUT,
            severity=Severity.HIGH,
            title="Horizontal overflow on page",
            description="Page content is 405px wide but viewport is 390px.",
            page_url="http://example.com/page-c",
            viewport="mobile",
            evidence={"scroll_width": 405, "viewport_width": 390, "overflow_px": 15},
        ),
    ]
    result = normalize_findings(raw)
    assert result["unique_finding_count"] == 1
    unique = result["unique_findings"][0]
    assert unique.title == "Horizontal overflow"
    assert len(unique.affected_pages) == 3
    assert unique.occurrences == 3
    details = unique.evidence.get("affected_page_details", [])
    assert len(details) == 3
    assert any("+26px" in d for d in details)
