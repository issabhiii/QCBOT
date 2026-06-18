"""Tests for form-label accessibility evidence and hidden control handling."""

from backend.models import Severity
from backend.services import accessibility_analyzer as a11y


def test_visible_unlabeled_input_has_selector_and_evidence():
    html = (
        "<html lang='en'><head><title>t</title></head><body>"
        "<input id='email' type='email' placeholder='Email'></body></html>"
    )
    findings = a11y.analyze_html(html, "http://x")
    match = [f for f in findings if f.title == "Form control missing label"]
    assert len(match) == 1
    f = match[0]
    assert f.selector == "input#email"
    assert f.evidence.get("tag_name") == "input"
    assert f.evidence.get("placeholder") == "Email"
    assert f.evidence.get("label_gap") == "placeholder_only"
    assert f.evidence.get("report_note") == "Placeholder text is not treated as an accessible label."
    assert f.evidence.get("visibility_state") == "visible"
    assert "placeholder text 'Email'" in f.description
    assert "outer_html" in f.evidence


def test_hidden_search_input_downgraded():
    html = (
        "<html lang='en'><head><title>t</title></head><body>"
        "<header><input id='site-search' type='search' class='sr-only' "
        "style='display:none'></header></body></html>"
    )
    findings = a11y.analyze_html(html, "http://x")
    match = [f for f in findings if "label" in f.title.lower()]
    assert len(match) == 1
    f = match[0]
    assert f.title == "Hidden form control missing label"
    assert f.severity == Severity.LOW
    assert f.evidence.get("visibility_state") == "hidden"
    assert f.evidence.get("skip_screenshot") is True
    assert f.evidence.get("dom_only") is True
    assert "search" in f.evidence.get("location_hint", "")


def test_chat_widget_input_location_hint():
    html = (
        "<html lang='en'><head><title>t</title></head><body>"
        "<div id='intercom-widget'><textarea></textarea></div></body></html>"
    )
    findings = a11y.analyze_html(html, "http://x")
    match = [f for f in findings if "label" in f.title.lower()]
    assert len(match) == 1
    assert "chat widget" in match[0].evidence.get("location_hint", "")
    assert match[0].selector == "textarea"


def test_labelled_input_not_reported():
    html = (
        "<html lang='en'><head><title>t</title></head><body>"
        "<label for='n'>Name</label><input id='n' type='text'></body></html>"
    )
    findings = a11y.analyze_html(html, "http://x")
    assert not any("label" in f.title.lower() for f in findings)


def test_finding_includes_dom_snippet():
    html = (
        "<html lang='en'><head><title>t</title></head><body>"
        "<input type='text' name='q'></body></html>"
    )
    findings = a11y.analyze_html(html, "http://x")
    f = next(x for x in findings if "label" in x.title.lower())
    assert f.evidence.get("name") == "q"
    assert len(f.evidence.get("outer_html", "")) <= 500


def test_hidden_recaptcha_control_ignored():
    html = (
        "<html lang='en'><head><title>t</title></head><body>"
        "<div class='g-recaptcha'>"
        "<textarea id='g-recaptcha-response' name='g-recaptcha-response' "
        "style='display:none'></textarea>"
        "</div></body></html>"
    )
    findings = a11y.analyze_html(html, "http://x")
    assert not any("label" in f.title.lower() for f in findings)
