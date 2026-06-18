"""Tests for the rule-based testing agent."""

from backend.agents.testing_agent import TestingAgent
from backend.models import (
    ConsoleMessage,
    FindingType,
    NetworkRequest,
    PageCapture,
    Severity,
    ViewportCapture,
)


def test_page_load_failure_is_critical():
    page = PageCapture(url="http://x", error="net::ERR_FAILED")
    findings = TestingAgent().run([page])
    assert any(f.severity == Severity.CRITICAL and f.type == FindingType.FUNCTIONAL for f in findings)


def test_pdf_download_navigation_not_critical():
    page = PageCapture(
        url="https://www.abhis.app/Abhinav%20Jain-Resume.pdf",
        error='Page.goto: Download is starting Call log: - navigating to "https://www.abhis.app/Abhinav%20Jain-Resume.pdf"',
    )
    findings = TestingAgent().run([page])
    assert not any(f.severity == Severity.CRITICAL for f in findings)


def test_file_download_capture_skipped():
    page = PageCapture(url="https://x.com/file.pdf", is_file_download=True, status=200)
    findings = TestingAgent().run([page])
    assert findings == []


def test_500_status_is_critical_network():
    page = PageCapture(url="http://x", status=500)
    findings = TestingAgent().run([page])
    assert any(f.type == FindingType.NETWORK and f.severity == Severity.CRITICAL for f in findings)


def test_404_status_is_high_network():
    page = PageCapture(url="http://x", status=404, discovered_via="direct")
    findings = TestingAgent().run([page])
    net = [f for f in findings if f.type == FindingType.NETWORK]
    assert net and net[0].severity == Severity.HIGH


def test_slow_load_flagged():
    page = PageCapture(url="http://x", status=200, load_time_ms=9000)
    findings = TestingAgent().run([page])
    assert any(f.title == "Slow page load" for f in findings)


def test_failed_request_flagged_for_user_api():
    page = PageCapture(
        url="http://x",
        status=200,
        network_requests=[NetworkRequest(url="http://x/api/checkout", failed=True, resource_type="fetch")],
    )
    findings = TestingAgent().run([page])
    assert any(f.title == "Failed network request" for f in findings)


def test_analytics_failure_not_flagged():
    page = PageCapture(
        url="http://x",
        status=200,
        network_requests=[
            NetworkRequest(
                url="https://analytics.google.com/g/collect?v=2",
                failed=True,
                resource_type="xhr",
            )
        ],
    )
    findings = TestingAgent().run([page])
    assert not any("Failed" in f.title for f in findings if f.type == FindingType.NETWORK)


def test_console_error_flagged():
    from backend.services.console_analyzer import analyze_console_messages

    page = PageCapture(
        url="http://x", status=200,
        console_messages=[ConsoleMessage(level="error", text="Uncaught TypeError")],
    )
    findings = analyze_console_messages([page])
    assert any(f.title == "JavaScript console error" for f in findings)


def test_framework_console_noise_suppressed():
    from backend.services.console_analyzer import analyze_console_messages

    page = PageCapture(
        url="http://x",
        status=200,
        console_messages=[
            ConsoleMessage(level="warning", text="React Router Future Flag Warning: v7_startTransition"),
            ConsoleMessage(level="error", text="NexusFlow analytics bootstrap failed: telemetry module unavailable"),
        ],
    )
    findings = analyze_console_messages([page])
    titles = {f.title for f in findings if f.type == FindingType.CONSOLE}
    assert "JavaScript console error" in titles
    assert not any("Future Flag" in f.description for f in findings)


def test_hydration_error_flagged():
    page = PageCapture(
        url="http://x", status=200,
        console_messages=[ConsoleMessage(level="error", text="Hydration failed because ...")],
    )
    findings = TestingAgent().run([page])
    assert any(f.title == "Hydration error" for f in findings)


def test_layout_finding_attaches_screenshot():
    page = PageCapture(
        url="http://x", status=200,
        viewports=[
            ViewportCapture(
                viewport="desktop", width=1440, height=900, screenshot="shot.png",
                layout_metrics={"viewportWidth": 1440, "scrollWidth": 1700,
                                "overflowElements": [], "verticalGaps": []},
            )
        ],
    )
    findings = TestingAgent().run([page])
    overflow = [f for f in findings if f.title == "Horizontal overflow on page"]
    assert overflow and overflow[0].screenshot == "shot.png"
