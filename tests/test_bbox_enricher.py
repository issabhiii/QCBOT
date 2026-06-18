"""Tests for bounding box enrichment."""

from backend.models import Finding, FindingType, PageCapture, Severity, ViewportCapture
from backend.services.bbox_enricher import enrich_findings_with_bboxes, gap_bounding_box


def test_gap_bounding_box():
    bbox = gap_bounding_box({"gap_px": 320, "at": 500}, 1440)
    assert bbox == {"x": 0, "y": 500, "width": 1440, "height": 320}


def test_finding_gets_bbox_from_layout_metrics():
    finding = Finding(
        type=FindingType.ACCESSIBILITY,
        severity=Severity.HIGH,
        title="Image missing alt text",
        description="missing alt",
        page_url="http://127.0.0.1:5173/",
        selector="img.hero-image",
        viewport="desktop",
    )
    page = PageCapture(
        url="http://127.0.0.1:5173/",
        viewports=[
            ViewportCapture(
                viewport="desktop",
                width=1440,
                height=900,
                layout_metrics={
                    "viewportWidth": 1440,
                    "elementBoxes": {
                        "img.hero-image": {"x": 100, "y": 200, "width": 400, "height": 300},
                    },
                },
            )
        ],
    )
    enrich_findings_with_bboxes([finding], [page])
    assert finding.evidence["bounding_box"]["x"] == 100
    assert finding.evidence["bounding_box"]["width"] == 400


def test_vertical_gap_bbox_attached():
    finding = Finding(
        type=FindingType.LAYOUT,
        severity=Severity.MEDIUM,
        title="Excessive Vertical Gap",
        description="gap",
        page_url="http://127.0.0.1:5173/contact",
        viewport="desktop",
        evidence={"gap_px": 550, "at": 400},
    )
    page = PageCapture(
        url="http://127.0.0.1:5173/contact",
        viewports=[
            ViewportCapture(
                viewport="desktop",
                width=1440,
                height=900,
                layout_metrics={"viewportWidth": 1440},
            )
        ],
    )
    enrich_findings_with_bboxes([finding], [page])
    assert finding.evidence["bounding_box"]["height"] == 550
