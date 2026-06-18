"""Tests for screenshot-based evidence capture."""

from pathlib import Path

import pytest

from backend.models import (
    ConsoleMessage,
    Finding,
    FindingType,
    NetworkRequest,
    PageCapture,
    Severity,
    ViewportCapture,
)
from backend.services import evidence_capture as ec


@pytest.fixture
def screenshots_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(ec, "SCREENSHOTS_DIR", tmp_path)
    return tmp_path


def test_attach_evidence_copies_and_annotates(screenshots_tmp):
    report_id = "rep01"
    source_name = f"{report_id}_home_desktop.png"
    source_path = screenshots_tmp / source_name
    source_path.write_bytes(_minimal_png())

    pages = [
        PageCapture(
            url="https://example.com/",
            viewports=[
                ViewportCapture(
                    viewport="desktop",
                    width=1440,
                    height=900,
                    screenshot=source_name,
                    layout_metrics={
                        "elementBoxes": {"div.broken": {"x": 10, "y": 20, "width": 100, "height": 50}}
                    },
                )
            ],
            console_messages=[ConsoleMessage(level="error", text="Failed to load image")],
            network_requests=[NetworkRequest(url="https://example.com/missing.png", status=404)],
        )
    ]
    finding = Finding(
        type=FindingType.NETWORK,
        severity=Severity.HIGH,
        title="Broken image asset",
        description="Image failed to load",
        page_url="https://example.com/",
        viewport="desktop",
        selector="div.broken",
        evidence={"url": "https://example.com/missing.png"},
    )

    ec.attach_evidence_pack([finding], pages, report_id)

    assert finding.screenshot
    assert finding.evidence["screenshot_path"]
    assert finding.evidence["annotated_screenshot_path"]
    assert finding.evidence["browser"] == "chromium"
    assert finding.evidence["device"] == "desktop"
    assert finding.evidence["reproduction_steps"]
    assert finding.evidence["console_context"]
    assert finding.evidence["network_context"]

    original = screenshots_tmp / finding.evidence["screenshot_path"]
    annotated = screenshots_tmp / finding.evidence["annotated_screenshot_path"]
    assert original.exists()
    assert annotated.exists()


def test_attach_evidence_idempotent(screenshots_tmp):
    report_id = "rep02"
    source_name = f"{report_id}_page_desktop.png"
    (screenshots_tmp / source_name).write_bytes(_minimal_png())

    pages = [
        PageCapture(
            url="https://x.com/",
            viewports=[ViewportCapture(viewport="desktop", width=800, height=600, screenshot=source_name)],
        )
    ]
    finding = Finding(
        type=FindingType.FUNCTIONAL,
        severity=Severity.MEDIUM,
        title="Test",
        description="d",
        page_url="https://x.com/",
    )
    ec.attach_evidence_pack([finding], pages, report_id)
    first_shot = finding.screenshot
    ec.attach_evidence_pack([finding], pages, report_id)
    assert finding.screenshot == first_shot


def _minimal_png() -> bytes:
    try:
        from PIL import Image
        import io

        img = Image.new("RGB", (200, 100), color=(240, 240, 240))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
    except ImportError:
        # 1x1 PNG
        return (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\x00\x01"
            b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
        )
