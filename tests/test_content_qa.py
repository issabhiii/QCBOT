"""Tests for enterprise content QA — dictionaries, confidence, grouping."""

from backend.models import PageCapture
from backend.services.content_checker import (
    ContentQCResult,
    _should_skip_word,
    check_content,
    load_global_dictionary,
)
from backend.services.site_dictionary_builder import build_site_dictionary


def test_global_dictionary_includes_telecom_terms():
    words = load_global_dictionary()
    for term in ("Ooredoo", "Nojoom", "eSIM", "VoLTE", "OAuth", "JWT", "WhatsApp"):
        assert term in words or term.lower() in words


def test_should_skip_brands_and_acronyms():
    wl = load_global_dictionary()
    assert _should_skip_word("Ooredoo", wl)
    assert _should_skip_word("JWT", wl)
    assert _should_skip_word("eSIM", wl)
    assert _should_skip_word("OAuth", wl)
    assert _should_skip_word("API", wl)
    assert not _should_skip_word("Seconday", wl)


def test_site_dictionary_learns_repeated_brand():
    pages = [
        PageCapture(
            url="http://x/",
            html="<nav><a>Qatarna</a></nav><h1>Qatarna Plans</h1><p>Qatarna is great</p>",
        ),
        PageCapture(
            url="http://x/plans",
            html="<h2>Qatarna</h2><p>Choose your Qatarna plan</p>",
        ),
    ]
    site = build_site_dictionary(pages)
    assert "Qatarna" in site or "qatarna" in site


def test_telecom_terms_not_flagged():
    pages = [
        PageCapture(
            url="http://x/",
            html="<main><p>Ooredoo Nojoom Shahry eSIM VoLTE OAuth JWT UrbanPoint</p></main>",
        )
    ]
    result = check_content(pages)
    assert isinstance(result, ContentQCResult)
    spelling = [f for f in result.findings if "spelling" in f.title.lower()]
    assert not spelling
    for s in result.suggestions:
        assert s.get("word") not in ("Ooredoo", "Nojoom", "JWT", "eSIM")


def test_obvious_typos_flagged_grouped():
    pages = [
        PageCapture(
            url="http://x/products",
            html="<main><p>Our Seconday plan for Buisness customers. Recieve benefits.</p></main>",
        )
    ]
    result = check_content(pages)
    spelling = [f for f in result.findings if f.title == "Possible spelling issues"]
    assert spelling
    issues = spelling[0].evidence.get("issues", [])
    words = {i["word"].lower() for i in issues}
    assert "seconday" in words
    assert spelling[0].evidence.get("count", 0) >= 2


def test_placeholder_and_todo_detected():
    pages = [
        PageCapture(
            url="http://x/",
            html="<main><p>Lorem ipsum dolor sit amet</p><p>TODO: replace pricing copy</p></main>",
        )
    ]
    result = check_content(pages)
    titles = {f.title for f in result.findings}
    assert "Placeholder text found" in titles or "Visible TODO in content" in titles


def test_empty_button_detected():
    pages = [
        PageCapture(
            url="http://x/",
            html="<main><button></button><h1>Welcome</h1></main>",
            title="Welcome",
        )
    ]
    result = check_content(pages)
    assert any("Empty button" in f.title for f in result.findings)


def test_low_confidence_goes_to_suggestions_not_findings():
    pages = [
        PageCapture(
            url="http://x/",
            html="<main><p>Xylophonebrandword zzqxv</p></main>",
        )
    ]
    result = check_content(pages)
    # Uncertain tokens should not flood objective spelling findings
    high_spelling = [
        f for f in result.findings
        if f.title == "Possible spelling issues"
        and any(i.get("confidence") == "LOW" for i in (f.evidence or {}).get("issues", []))
    ]
    assert not high_spelling
