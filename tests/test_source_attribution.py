"""Tests for source attribution and fix recommendation engine."""

from backend.models import Finding, FindingType, RepoAnalysis, Severity
from backend.services import source_attribution as sa


def _make_repo(tmp_path):
    """Create a minimal Next.js-style repo for attribution tests."""
    (tmp_path / "package.json").write_text(
        '{"name":"demo","homepage":"https://example.com"}', encoding="utf-8"
    )
    pages = tmp_path / "src" / "components"
    pages.mkdir(parents=True)
    (pages / "ContactSection.tsx").write_text(
        'export function ContactSection() {\n'
        '  return (\n'
        '    <section className="mt-96 py-20 contact-hero">\n'
        '      <h2>Contact Us Today</h2>\n'
        '      <img src="/logo.png" />\n'
        '      <input type="email" name="email" />\n'
        '    </section>\n'
        '  );\n'
        '}\n',
        encoding="utf-8",
    )
    (pages / "WideBanner.tsx").write_text(
        'export const WideBanner = () => (\n'
        '  <div className="w-[2200px] overflow-banner">Too wide - overflow</div>\n'
        ');\n',
        encoding="utf-8",
    )
    (tmp_path / "src" / "pages").mkdir(parents=True)
    (tmp_path / "src" / "pages" / "index.tsx").write_text(
        'import { ContactSection } from "../components/ContactSection";\n'
        'export default () => <ContactSection />;\n',
        encoding="utf-8",
    )
    return tmp_path


def test_extract_dom_context_from_selector():
    finding = Finding(
        type=FindingType.LAYOUT,
        severity=Severity.MEDIUM,
        title="Excessive Vertical Gap",
        description="gap",
        selector="section.contact-hero",
        page_url="https://example.com/",
    )
    ctx = sa.extract_dom_context(finding)
    assert ctx.tag == "section"
    assert "contact-hero" in ctx.classes
    assert ctx.page_route == "/"


def test_extract_dom_context_from_html_evidence():
    finding = Finding(
        type=FindingType.ACCESSIBILITY,
        severity=Severity.HIGH,
        title="Image missing alt text",
        description="no alt",
        evidence={"html": '<img id="hero-img" class="mt-96 logo" src="/a.png">'},
        page_url="https://example.com/about",
    )
    ctx = sa.extract_dom_context(finding)
    assert ctx.tag == "img"
    assert ctx.element_id == "hero-img"
    assert "mt-96" in ctx.tailwind_classes


def test_className_matching(tmp_path):
    repo = _make_repo(tmp_path)
    finding = Finding(
        type=FindingType.LAYOUT,
        severity=Severity.MEDIUM,
        title="Excessive Vertical Gap",
        description="380px gap",
        selector="section.contact-hero",
        page_url="https://example.com/",
        evidence={"dom_context": {"classes": ["contact-hero", "mt-96"], "tailwind_classes": ["mt-96"]}},
    )
    result = sa.attribute_finding(finding, repo)
    assert result.file and "ContactSection" in result.file
    assert result.confidence >= 0.35
    assert "className" in result.matched_on or "tailwind" in result.matched_on


def test_tailwind_spacing_attribution(tmp_path):
    repo = _make_repo(tmp_path)
    finding = Finding(
        type=FindingType.LAYOUT,
        severity=Severity.MEDIUM,
        title="Excessive Vertical Gap",
        description="Detected 380px gap",
        evidence={"tailwind_classes": ["mt-96"], "dom_context": {"tailwind_classes": ["mt-96"]}},
        page_url="https://example.com/",
    )
    result = sa.attribute_finding(finding, repo)
    assert result.file
    assert "mt-96" in (repo / result.file).read_text(encoding="utf-8")
    assert "tailwind" in result.matched_on


def test_fixed_width_overflow_attribution(tmp_path):
    repo = _make_repo(tmp_path)
    finding = Finding(
        type=FindingType.RESPONSIVE,
        severity=Severity.MEDIUM,
        title="Element extends beyond viewport",
        description="overflow",
        selector="div.overflow-banner",
        evidence={"selector": "div.overflow-banner", "dom_context": {"classes": ["overflow-banner"]}},
        page_url="https://example.com/",
    )
    result = sa.attribute_finding(finding, repo)
    assert result.file and "WideBanner" in result.file
    assert result.confidence > 0


def test_missing_alt_attribution(tmp_path):
    repo = _make_repo(tmp_path)
    finding = Finding(
        type=FindingType.ACCESSIBILITY,
        severity=Severity.HIGH,
        title="Image missing alt text",
        description="no alt",
        page_url="https://example.com/",
        evidence={
            "html": '<img src="/logo.png" class="logo">',
            "dom_context": {"tag": "img", "classes": ["logo"]},
        },
    )
    result = sa.attribute_finding(finding, repo)
    assert result.file
    assert result.line >= 1


def test_text_snippet_matching(tmp_path):
    repo = _make_repo(tmp_path)
    finding = Finding(
        type=FindingType.LAYOUT,
        severity=Severity.MEDIUM,
        title="Excessive Vertical Gap",
        description="gap",
        page_url="https://example.com/",
        evidence={"dom_context": {"text_snippet": "Contact Us Today"}},
    )
    result = sa.attribute_finding(finding, repo)
    assert result.file and "ContactSection" in result.file
    assert "text snippet" in result.matched_on


def test_static_finding_high_confidence(tmp_path):
    repo = _make_repo(tmp_path)
    finding = Finding(
        type=FindingType.STATIC_CODE,
        severity=Severity.HIGH,
        title="Missing alt attribute on image",
        description="no alt",
        file="src/components/ContactSection.tsx",
        line=6,
    )
    result = sa.attribute_finding(finding, repo)
    assert result.confidence >= 0.9
    assert result.file == "src/components/ContactSection.tsx"
    assert result.component == "ContactSection"


def test_no_match_fallback(tmp_path):
    repo = _make_repo(tmp_path)
    finding = Finding(
        type=FindingType.NETWORK,
        severity=Severity.HIGH,
        title="Request returned HTTP 404",
        description="not found",
        page_url="https://example.com/missing-page-xyz",
        evidence={"url": "https://example.com/missing-page-xyz", "status": 404},
    )
    result = sa.attribute_finding(finding, repo)
    assert result.confidence == 0.0
    assert result.file is None


def test_confidence_scoring_increases_with_signals(tmp_path):
    repo = _make_repo(tmp_path)

    weak = Finding(
        type=FindingType.LAYOUT,
        severity=Severity.MEDIUM,
        title="Excessive Vertical Gap",
        description="gap",
        evidence={},
        page_url="https://example.com/",
    )
    strong = Finding(
        type=FindingType.LAYOUT,
        severity=Severity.MEDIUM,
        title="Excessive Vertical Gap",
        description="gap",
        selector="section.contact-hero",
        page_url="https://example.com/",
        evidence={
            "dom_context": {
                "classes": ["contact-hero", "mt-96"],
                "text_snippet": "Contact Us Today",
                "tailwind_classes": ["mt-96"],
            }
        },
    )
    weak_result = sa.attribute_finding(weak, repo)
    strong_result = sa.attribute_finding(strong, repo)
    assert strong_result.confidence > weak_result.confidence


def test_recommend_fix_vertical_gap():
    finding = Finding(
        type=FindingType.LAYOUT,
        severity=Severity.MEDIUM,
        title="Excessive Vertical Gap",
        description="380px gap",
        evidence={"dom_context": {"tailwind_classes": ["mt-96"]}},
    )
    ctx = sa.extract_dom_context(finding)
    sa.recommend_fix(finding, ctx, sa.AttributionResult())
    assert finding.root_cause
    assert finding.suggested_fix
    assert "mt-96" in finding.suggested_fix
    assert finding.before_after_example


def test_recommend_fix_horizontal_overflow():
    finding = Finding(
        type=FindingType.LAYOUT,
        severity=Severity.HIGH,
        title="Horizontal overflow on page",
        description="scroll",
        evidence={"dom_context": {"tailwind_classes": ["w-[2200px]"]}},
    )
    ctx = sa.extract_dom_context(finding)
    sa.recommend_fix(finding, ctx, sa.AttributionResult())
    assert "w-full" in finding.suggested_fix or "max-w" in finding.suggested_fix
    assert finding.before_after_example


def test_recommend_fix_missing_alt():
    finding = Finding(
        type=FindingType.ACCESSIBILITY,
        severity=Severity.HIGH,
        title="Image missing alt text",
        description="no alt",
    )
    sa.recommend_fix(finding, sa.DomContext(), sa.AttributionResult())
    assert "alt" in finding.suggested_fix.lower()
    assert finding.before_after_example


def test_recommend_fix_console_error():
    finding = Finding(
        type=FindingType.CONSOLE,
        severity=Severity.HIGH,
        title="JavaScript console error",
        description="TypeError: x is undefined",
        evidence={"location": "https://example.com/app.js:42"},
    )
    sa.recommend_fix(finding, sa.DomContext(), sa.AttributionResult())
    assert finding.root_cause
    assert "stack trace" in finding.suggested_fix.lower() or "devtools" in finding.suggested_fix.lower()


def test_enrich_finding_populates_fields(tmp_path):
    repo = _make_repo(tmp_path)
    finding = Finding(
        type=FindingType.ACCESSIBILITY,
        severity=Severity.HIGH,
        title="Image missing alt text",
        description="no alt",
        page_url="https://example.com/",
        evidence={"dom_context": {"classes": ["logo"], "tag": "img"}},
    )
    enriched = sa.enrich_finding(finding, repo)
    assert enriched.likely_file
    assert enriched.root_cause
    assert enriched.suggested_fix
    assert enriched.attribution_confidence is not None


def test_enrich_findings_without_repo_still_recommends():
    finding = Finding(
        type=FindingType.NETWORK,
        severity=Severity.HIGH,
        title="Request returned HTTP 500",
        description="server error",
        evidence={"status": 500, "url": "https://api.example.com/data"},
    )
    results = sa.enrich_findings([finding], "")
    assert results[0].root_cause
    assert results[0].suggested_fix
    assert results[0].likely_file is None


def test_enrich_findings_batch(tmp_path):
    repo = _make_repo(tmp_path)
    analysis = RepoAnalysis(framework="React", pages=["/"])
    findings = [
        Finding(
            type=FindingType.STATIC_CODE,
            severity=Severity.CRITICAL,
            title="Possible hardcoded secret",
            description="secret",
            file="src/components/ContactSection.tsx",
            line=1,
        ),
        Finding(
            type=FindingType.LAYOUT,
            severity=Severity.MEDIUM,
            title="Excessive Vertical Gap",
            description="gap",
            evidence={"dom_context": {"tailwind_classes": ["mt-96"]}},
            page_url="https://example.com/",
        ),
    ]
    enriched = sa.enrich_findings(findings, repo, analysis)
    assert len(enriched) == 2
    assert all(f.root_cause for f in enriched)
    assert enriched[0].attribution_confidence >= 0.9


def test_finding_to_dict_includes_attribution(tmp_path):
    repo = _make_repo(tmp_path)
    finding = Finding(
        type=FindingType.LAYOUT,
        severity=Severity.MEDIUM,
        title="Excessive Vertical Gap",
        description="gap",
        evidence={"dom_context": {"classes": ["contact-hero"]}},
        page_url="https://example.com/",
    )
    enriched = sa.enrich_finding(finding, repo)
    data = enriched.to_dict()
    assert "attribution" in data or enriched.likely_file
    assert data.get("root_cause") or enriched.root_cause
    assert data.get("suggested_fix") or enriched.suggested_fix


def test_detect_deploy_url(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "backend.services.deployment_discovery.verify_deployment_url",
        lambda url: (True, None),
    )
    (tmp_path / "package.json").write_text(
        '{"homepage": "https://myapp.vercel.app"}', encoding="utf-8"
    )
    assert sa.detect_deploy_url(tmp_path) == "https://myapp.vercel.app/"
    assert sa.detect_deploy_url(tmp_path / "missing") is None
