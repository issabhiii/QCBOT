"""Tests for non-functional button detection."""

from backend.agents.testing_agent import TestingAgent
from backend.models import FindingType, PageCapture, Severity
from backend.services.interaction_tester import _state_changed, classify_click_outcome


def test_dead_button_detected():
    page = PageCapture(
        url="http://127.0.0.1:5173/pricing",
        status=200,
        interaction_issues=[
            {
                "selector": "button.btn.btn-secondary.compare-btn",
                "text": "Compare plans",
                "page_url": "http://127.0.0.1:5173/pricing",
                "verdict": "dead",
                "confidence": "certain",
                "before_state": {"url": "http://127.0.0.1:5173/pricing"},
                "after_state": {"url": "http://127.0.0.1:5173/pricing"},
            }
        ],
    )
    findings = TestingAgent().run([page])
    dead = [f for f in findings if f.title == "Non-functional interactive element"]
    assert dead
    assert dead[0].severity == Severity.HIGH
    assert dead[0].confidence_level == "certain"
    assert "Compare plans" in dead[0].description
    assert dead[0].evidence.get("before_state")


def test_uncertain_tab_not_reported():
    """Component-pattern controls without observable change are not reported (precision over recall)."""
    page = PageCapture(
        url="http://127.0.0.1:5173/",
        status=200,
        title="Home",
        interaction_issues=[
            {
                "selector": "button.tab",
                "text": "Postpaid",
                "page_url": "http://127.0.0.1:5173/",
                "verdict": "uncertain",
                "confidence": "needs_review",
                "pattern": "tab",
            }
        ],
    )
    findings = TestingAgent().run([page])
    interaction = [f for f in findings if "interactive" in f.title.lower() or "non-functional" in f.title.lower()]
    assert not interaction


def test_functional_button_not_reported():
    page = PageCapture(url="http://127.0.0.1:5173/", status=200, interaction_issues=[])
    findings = TestingAgent().run([page])
    assert not any(f.title == "Non-functional interactive element" for f in findings)
    assert not any(f.title == "Interactive element — needs review" for f in findings)


def test_state_changed_detects_url_change():
    before = {"url": "http://a/", "bodyLength": 100, "dialogCount": 0, "expandedButtons": ""}
    after = {"url": "http://a/pricing", "bodyLength": 100, "dialogCount": 0, "expandedButtons": ""}
    assert _state_changed(before, after)


def test_state_unchanged_for_dead_click():
    state = {"url": "http://a/pricing", "bodyLength": 5000, "dialogCount": 0, "expandedButtons": ""}
    assert not _state_changed(state, dict(state))


def test_tab_aria_selected_change_is_functional():
    before = {
        "url": "http://a/",
        "title": "Home",
        "visibleTextHash": "abc",
        "domFingerprint": "111",
        "element": {"ariaSelected": "false", "tabPanelTextHash": "old"},
    }
    after = {
        "url": "http://a/",
        "title": "Home",
        "visibleTextHash": "abc",
        "domFingerprint": "222",
        "ariaSelectedGlobal": "button.tab=true",
        "element": {"ariaSelected": "true", "tabPanelTextHash": "new"},
    }
    verdict, signals = classify_click_outcome(before, after, pattern="tab")
    assert verdict == "functional"
    assert "tab_panel_changed" in signals or "dom_fingerprint_changed" in signals


def test_accordion_aria_expanded_change_is_functional():
    before = {
        "url": "http://a/",
        "title": "Home",
        "visibleTextHash": "abc",
        "domFingerprint": "111",
        "element": {"ariaExpanded": "false"},
        "ariaExpandedGlobal": "summary=false",
    }
    after = {
        "url": "http://a/",
        "title": "Home",
        "visibleTextHash": "abc",
        "domFingerprint": "111",
        "element": {"ariaExpanded": "true"},
        "ariaExpandedGlobal": "summary=true",
    }
    verdict, signals = classify_click_outcome(before, after, pattern="accordion")
    assert verdict == "functional"
    assert "aria_expanded_changed" in signals


def test_carousel_image_change_is_functional():
    before = {
        "url": "http://a/",
        "title": "Home",
        "visibleTextHash": "abc",
        "domFingerprint": "111",
        "element": {"visibleNearbyImages": "http://a/1.jpg"},
    }
    after = {
        "url": "http://a/",
        "title": "Home",
        "visibleTextHash": "abc",
        "domFingerprint": "111",
        "element": {"visibleNearbyImages": "http://a/2.jpg"},
    }
    verdict, signals = classify_click_outcome(before, after, pattern="carousel")
    assert verdict == "functional"
    assert "carousel_or_image_changed" in signals


def test_network_request_makes_control_functional():
    before = {"url": "http://a/", "title": "Home", "visibleTextHash": "abc", "domFingerprint": "111"}
    after = dict(before)
    verdict, signals = classify_click_outcome(before, after, network_requests=1, pattern="generic")
    assert verdict == "functional"
    assert signals == ["network_request"]


def test_tab_with_no_change_is_uncertain_not_dead():
    state = {
        "url": "http://a/",
        "title": "Home",
        "visibleTextHash": "abc",
        "domFingerprint": "111",
        "element": {"ariaSelected": "false"},
    }
    verdict, signals = classify_click_outcome(state, dict(state), pattern="tab")
    assert verdict == "uncertain"
    assert "no_observable_change_component_pattern" in signals
