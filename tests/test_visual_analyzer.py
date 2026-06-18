"""Tests for layout-metric interpretation."""

from backend.config import Thresholds
from backend.models import FindingType, Severity
from backend.services import visual_analyzer


def test_horizontal_overflow_detected():
    metrics = {"viewportWidth": 1440, "scrollWidth": 1600, "overflowElements": [], "verticalGaps": []}
    findings = visual_analyzer.analyze_layout_metrics(metrics, "http://x", "desktop")
    assert any(f.title == "Horizontal overflow on page" for f in findings)
    assert findings[0].severity == Severity.HIGH


def test_no_overflow_when_within_tolerance():
    metrics = {"viewportWidth": 1440, "scrollWidth": 1442, "overflowElements": [], "verticalGaps": []}
    findings = visual_analyzer.analyze_layout_metrics(metrics, "http://x", "desktop")
    assert not any(f.title == "Horizontal overflow on page" for f in findings)


def test_excessive_vertical_gap_disabled_by_default():
    """Vertical gap findings are demoted — disabled by default (QA_ENABLE_SUBJECTIVE_LAYOUT=false)."""
    metrics = {
        "viewportWidth": 1440,
        "scrollWidth": 1440,
        "overflowElements": [],
        "verticalGaps": [{
            "gap": 380,
            "gap_px": 380,
            "previous_selector": "section.contact-intro",
            "next_selector": "section.contact-form-section",
        }],
    }
    findings = visual_analyzer.analyze_layout_metrics(metrics, "http://x/contact", "desktop")
    assert not any(f.title == "Excessive Vertical Gap" for f in findings)


def test_excessive_vertical_gap_when_subjective_enabled(monkeypatch):
    from dataclasses import replace

    from backend.config import QC_CONFIG
    from backend.services import visual_analyzer as va

    monkeypatch.setattr(va, "QC_CONFIG", replace(QC_CONFIG, enable_subjective_layout=True))
    metrics = {
        "viewportWidth": 1440,
        "scrollWidth": 1440,
        "overflowElements": [],
        "verticalGaps": [{
            "gap": 380,
            "gap_px": 380,
            "previous_selector": "section.contact-intro",
            "next_selector": "section.contact-form-section",
        }],
    }
    findings = visual_analyzer.analyze_layout_metrics(metrics, "http://x/contact", "desktop")
    gaps = [f for f in findings if f.title == "Excessive Vertical Gap"]
    assert gaps and "380px" in gaps[0].description
    assert gaps[0].type == FindingType.LAYOUT


def test_normal_section_spacing_ignored():
    metrics = {
        "viewportWidth": 1440,
        "scrollWidth": 1440,
        "overflowElements": [],
        "verticalGaps": [{"gap": 120, "previous_selector": "section.a", "next_selector": "section.b"}],
    }
    findings = visual_analyzer.analyze_layout_metrics(metrics, "http://x", "desktop")
    assert not any(f.title == "Excessive Vertical Gap" for f in findings)


def test_text_clipping_detected():
    metrics = {
        "viewportWidth": 390,
        "scrollWidth": 390,
        "overflowElements": [],
        "verticalGaps": [],
        "clippedText": [{
            "selector": "blockquote.testimonial-quote",
            "clientHeight": 80,
            "scrollHeight": 160,
            "overflow": "hidden",
            "textLength": 120,
        }],
    }
    findings = visual_analyzer.analyze_layout_metrics(metrics, "http://x/", "mobile")
    clipped = [f for f in findings if f.title == "Text content may be clipped"]
    assert clipped
    assert clipped[0].severity == Severity.MEDIUM
    assert "blockquote.testimonial-quote" in clipped[0].description


def test_short_text_clipping_ignored():
    metrics = {
        "viewportWidth": 390,
        "scrollWidth": 390,
        "overflowElements": [],
        "verticalGaps": [],
        "clippedText": [{
            "selector": "span.badge",
            "clientHeight": 20,
            "scrollHeight": 30,
            "overflow": "hidden",
            "textLength": 10,
        }],
    }
    findings = visual_analyzer.analyze_layout_metrics(metrics, "http://x/", "mobile")
    assert not any(f.title == "Text content may be clipped" for f in findings)


def test_small_gap_ignored():
    metrics = {"viewportWidth": 1440, "scrollWidth": 1440, "overflowElements": [],
               "verticalGaps": [{"gap": 100}]}
    findings = visual_analyzer.analyze_layout_metrics(metrics, "http://x", "desktop")
    assert not any(f.title == "Excessive Vertical Gap" for f in findings)


def test_custom_threshold_when_subjective_enabled(monkeypatch):
    from dataclasses import replace

    from backend.config import QC_CONFIG
    from backend.services import visual_analyzer as va

    monkeypatch.setattr(va, "QC_CONFIG", replace(QC_CONFIG, enable_subjective_layout=True))
    th = Thresholds(max_vertical_gap_px=50)
    metrics = {"viewportWidth": 1440, "scrollWidth": 1440, "overflowElements": [],
               "verticalGaps": [{"gap": 100}]}
    findings = visual_analyzer.analyze_layout_metrics(metrics, "http://x", "desktop", th)
    assert any(f.title == "Excessive Vertical Gap" for f in findings)


def test_overlap_suppressed_by_default():
    metrics = {"viewportWidth": 1440, "scrollWidth": 1440, "overflowElements": [], "verticalGaps": [],
               "overlaps": [{"a": "div.sidebar", "b": "div.content", "overlapX": 50, "overlapY": 20}]}
    findings = visual_analyzer.analyze_layout_metrics(metrics, "http://x", "mobile")
    assert not any(f.title == "Overlapping content blocks" for f in findings)


def test_overlap_when_subjective_enabled(monkeypatch):
    from dataclasses import replace

    from backend.config import QC_CONFIG
    from backend.services import visual_analyzer as va

    monkeypatch.setattr(va, "QC_CONFIG", replace(QC_CONFIG, enable_subjective_layout=True))
    metrics = {"viewportWidth": 1440, "scrollWidth": 1440, "overflowElements": [], "verticalGaps": [],
               "overlaps": [{"a": "div.sidebar", "b": "div.content", "overlapX": 50, "overlapY": 20}]}
    findings = visual_analyzer.analyze_layout_metrics(metrics, "http://x", "mobile")
    assert any(f.title == "Overlapping content blocks" for f in findings)


def test_container_child_overlap_suppressed():
    metrics = {"viewportWidth": 1440, "scrollWidth": 1440, "overflowElements": [], "verticalGaps": [],
               "overlaps": [{"a": "div#root", "b": "header.site-header", "overlapX": 200, "overlapY": 40}]}
    findings = visual_analyzer.analyze_layout_metrics(metrics, "http://x", "desktop")
    assert not any(f.title == "Overlapping content blocks" for f in findings)


def test_hidden_content_detected():
    metrics = {
        "viewportWidth": 390,
        "scrollWidth": 390,
        "overflowElements": [],
        "verticalGaps": [],
        "hiddenContent": [
            {
                "selector": "div.hidden-copy",
                "reason": "visibility:hidden",
                "x": 10,
                "y": 200,
                "width": 320,
                "height": 80,
            }
        ],
    }
    findings = visual_analyzer.analyze_layout_metrics(metrics, "http://x/", "mobile")
    assert not any(f.title == "Hidden content block detected" for f in findings)


def test_spatial_suppression_dedupes_clipped_text():
    clip = {
        "selector": "div.long-copy",
        "clientHeight": 80,
        "scrollHeight": 200,
        "overflow": "hidden",
        "textLength": 140,
        "x": 100,
        "y": 150,
        "width": 220,
        "height": 80,
    }
    metrics = {
        "viewportWidth": 390,
        "scrollWidth": 390,
        "overflowElements": [],
        "verticalGaps": [],
        "clippedText": [clip, {**clip, "selector": "div.long-copy-2"}],
    }
    findings = visual_analyzer.analyze_layout_metrics(metrics, "http://x/", "mobile")
    clipped = [f for f in findings if f.title == "Text content may be clipped"]
    assert len(clipped) == 1
