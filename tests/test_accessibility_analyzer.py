"""Tests for the offline HTML accessibility audit and axe mapping."""

from backend.models import FindingType, Severity
from backend.services import accessibility_analyzer as a11y


def test_missing_alt():
    html = "<html lang='en'><head><title>t</title></head><body><img src='a.png'></body></html>"
    findings = a11y.analyze_html(html, "http://x")
    assert any(f.title == "Image missing alt text" for f in findings)


def test_image_with_alt_ok():
    html = "<html lang='en'><head><title>t</title></head><body><img src='a.png' alt='cat'></body></html>"
    findings = a11y.analyze_html(html, "http://x")
    assert not any(f.title == "Image missing alt text" for f in findings)


def test_unlabelled_input():
    html = "<html lang='en'><head><title>t</title></head><body><input type='text'></body></html>"
    findings = a11y.analyze_html(html, "http://x")
    assert any(f.title == "Form control missing label" for f in findings)


def test_labelled_input_ok():
    html = ("<html lang='en'><head><title>t</title></head><body>"
            "<label for='n'>Name</label><input id='n' type='text'></body></html>")
    findings = a11y.analyze_html(html, "http://x")
    assert not any(f.title == "Form control missing label" for f in findings)


def test_missing_lang():
    html = "<html><head><title>t</title></head><body><p>hi</p></body></html>"
    findings = a11y.analyze_html(html, "http://x")
    assert any(f.title == "Missing document language" for f in findings)


def test_duplicate_ids():
    html = ("<html lang='en'><head><title>t</title></head><body>"
            "<div id='dup'></div><div id='dup'></div></body></html>")
    findings = a11y.analyze_html(html, "http://x")
    assert any(f.title == "Duplicate element id" for f in findings)


def test_axe_mapping_severity():
    results = {
        "violations": [
            {"id": "color-contrast", "impact": "serious", "help": "Contrast",
             "description": "low contrast", "helpUrl": "http://h",
             "nodes": [{"target": ["div"], "html": "<div></div>"}]}
        ]
    }
    findings = a11y.map_axe_results(results, "http://x")
    assert len(findings) == 1
    assert findings[0].severity == Severity.LOW
    assert findings[0].type == FindingType.ACCESSIBILITY
