"""Tests for enterprise QC pivot features."""

from backend.config import QC_CONFIG
from backend.models import ConsoleMessage, Finding, FindingType, PageCapture, Severity
from backend.services.console_analyzer import analyze_console_messages, collect_console_logs
from backend.services.content_checker import check_content
from backend.services.finding_normalizer import _rollup_broken_assets, partition_visual_suggestions
from backend.services.journey_runner import parse_journey_text
from backend.services.lighthouse_runner import _findings_from_audit, _parse_lighthouse_json
from backend.services.security_audit import _redact, _scan_html_js_secrets
from backend.services.visual_analyzer import analyze_layout_metrics


def test_vertical_gap_not_in_objective_findings_by_default():
    metrics = {
        "viewportWidth": 1440,
        "scrollWidth": 1440,
        "overflowElements": [],
        "verticalGaps": [{"gap": 400, "previous_selector": "a", "next_selector": "b"}],
    }
    findings = analyze_layout_metrics(metrics, "http://x", "desktop")
    assert not findings


def test_broken_asset_grouping():
    raw = [
        Finding(
            type=FindingType.NETWORK,
            severity=Severity.HIGH,
            title="Broken image asset",
            description="x",
            page_url="http://x/a",
            evidence={"url": "http://x/img1.png"},
        ),
        Finding(
            type=FindingType.NETWORK,
            severity=Severity.HIGH,
            title="Broken image asset",
            description="x",
            page_url="http://x/b",
            evidence={"url": "http://x/img2.png"},
        ),
        Finding(
            type=FindingType.NETWORK,
            severity=Severity.HIGH,
            title="Broken image asset",
            description="x",
            page_url="http://x/c",
            evidence={"url": "http://x/img3.png"},
        ),
        Finding(
            type=FindingType.NETWORK,
            severity=Severity.HIGH,
            title="Broken image asset",
            description="x",
            page_url="http://x/d",
            evidence={"url": "http://x/img4.png"},
        ),
    ]
    grouped = _rollup_broken_assets(raw)
    assert len(grouped) == 1
    assert grouped[0].title == "Multiple broken image assets"
    assert grouped[0].evidence["total_count"] == 4


def test_console_logs_collected_not_all_findings():
    page = PageCapture(
        url="http://x",
        status=200,
        console_messages=[
            ConsoleMessage(level="info", text="App started"),
            ConsoleMessage(level="warning", text="React Router Future Flag Warning: v7"),
        ],
    )
    logs = collect_console_logs([page])
    assert len(logs) == 2
    findings = analyze_console_messages([page])
    assert not findings  # info + suppressed framework warning


def test_console_secret_becomes_security_finding():
    page = PageCapture(
        url="http://x",
        status=200,
        console_messages=[
            ConsoleMessage(level="log", text="api_key=sk_live_abcdefghijklmnop"),
        ],
    )
    findings = analyze_console_messages([page])
    assert any(f.type == FindingType.SECURITY for f in findings)
    assert "REDACTED" in findings[0].description or "api_key" in findings[0].description


def test_journey_parsing():
    plan = parse_journey_text(
        "from the home page, find the business page and check if it works"
    )
    assert plan.verify_works
    assert any(s.action == "start_home" for s in plan.steps)
    assert any(s.action == "find_page" and "business" in (s.target or "") for s in plan.steps)


def test_lighthouse_grouped_finding():
    audit = {
        "status": "completed",
        "device": "desktop",
        "scores": {"performance": 45, "accessibility": 88, "best-practices": 90, "seo": 92},
    }
    findings = _findings_from_audit(audit, "http://x")
    assert any("Performance" in f.title for f in findings)
    assert not any("SEO" in f.title for f in findings)


def test_lighthouse_parse_json():
    data = {
        "categories": {
            "performance": {"score": 0.61},
            "accessibility": {"score": 0.88},
            "best-practices": {"score": 0.9},
            "seo": {"score": 0.92},
        },
        "audits": {
            "largest-contentful-paint": {"displayValue": "2.1 s"},
            "cumulative-layout-shift": {"numericValue": 0.05},
        },
    }
    parsed = _parse_lighthouse_json(data, "http://x", "desktop")
    assert parsed["scores"]["performance"] == 61


def test_exposed_secret_redacted():
    page = PageCapture(
        url="http://x",
        html='<script>const key = "sk_live_abcdefghijklmnop"</script>',
    )
    findings = _scan_html_js_secrets(page)
    assert findings
    assert "REDACTED" in findings[0].evidence.get("match_redacted", "")


def test_partition_visual_suggestions():
    objective, suggestions = partition_visual_suggestions([
        Finding(type=FindingType.NETWORK, severity=Severity.HIGH, title="Broken link", description="x"),
        Finding(type=FindingType.VISUAL_SUGGESTION, severity=Severity.LOW, title="Excessive Vertical Gap", description="x"),
    ])
    assert len(objective) == 1
    assert len(suggestions) == 1


def test_placeholder_content_detection():
    page = PageCapture(url="http://x", html="<main><p>Lorem ipsum dolor sit amet</p></main>")
    result = check_content([page])
    assert any("Placeholder" in f.title for f in result.findings)


def test_content_dictionary_term_not_flagged():
    page = PageCapture(url="http://x", html="<main><p>Ooredoo offers Shahry plans in Qatar</p></main>")
    result = check_content([page])
    assert not any(
        "Ooredoo" in f.description or "Shahry" in f.description
        for f in result.findings
        if "spelling" in f.title.lower()
    )


def test_device_matrix_from_exploration_captures(monkeypatch):
    from dataclasses import replace

    from backend.models import ViewportCapture
    import backend.services.browser_matrix as bm
    from backend.config import QC_CONFIG

    monkeypatch.setattr(
        bm,
        "QC_CONFIG",
        replace(QC_CONFIG, devices=("desktop", "iPhone14", "Pixel7")),
    )

    pages = [
        PageCapture(
            url="https://example.com/",
            viewports=[
                ViewportCapture(
                    viewport="desktop",
                    width=1440,
                    height=900,
                    layout_metrics={"scrollWidth": 1440, "viewportWidth": 1440},
                ),
                ViewportCapture(
                    viewport="mobile",
                    width=390,
                    height=844,
                    layout_metrics={"scrollWidth": 520, "viewportWidth": 390},
                ),
            ],
        )
    ]
    results, findings = bm.run_device_matrix("https://example.com/", pages=pages)
    assert any(r.get("device") == "desktop" for r in results)
    assert any(r.get("device") == "iPhone14" for r in results)
    assert not any(f.title.startswith("Device-specific horizontal overflow") for f in findings)


def test_enterprise_qc_survives_device_matrix_failure(monkeypatch):
    from backend.models import Report, RunMode, RunStatus
    from backend.services.enterprise_qc import run_enterprise_qc

    def _boom(*_a, **_kw):
        raise RuntimeError("playwright asyncio conflict")

    monkeypatch.setattr(
        "backend.services.enterprise_qc.run_device_matrix",
        _boom,
    )
    report = Report(
        report_id="test",
        mode=RunMode.URL,
        target="https://example.com/",
        status=RunStatus.RUNNING,
        pages=[PageCapture(url="https://example.com/", status=200)],
    )
    out = run_enterprise_qc(report, "https://example.com/")
    assert out.device_matrix == [{"status": "skipped", "reason": "playwright asyncio conflict"}]
    assert "device_matrix: playwright asyncio conflict" in out.qc_sections.get("warnings", [])
