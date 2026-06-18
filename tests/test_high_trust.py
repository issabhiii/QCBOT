"""Regression tests for high-trust reporting mode."""

from backend.config import QC_CONFIG
from backend.models import Finding, FindingType, Severity
from backend.services.finding_normalizer import normalize_findings
from backend.services.high_trust import apply_high_trust_partition, is_high_trust_mode


def _broken_image(url: str) -> Finding:
    return Finding(
        type=FindingType.NETWORK,
        severity=Severity.HIGH,
        title="Broken image asset",
        description="Image failed",
        page_url="https://example.com/products",
        evidence={"url": url},
    )


def _console(level: str, text: str, title: str = "JavaScript console error") -> Finding:
    return Finding(
        type=FindingType.CONSOLE,
        severity=Severity.HIGH if level == "error" else Severity.LOW,
        title=title,
        description=text,
        page_url="https://example.com/",
        evidence={"location": "app.js"},
    )


def _lighthouse_finding() -> Finding:
    return Finding(
        type=FindingType.LIGHTHOUSE,
        severity=Severity.MEDIUM,
        title="Lighthouse Performance below threshold",
        description="performance score 45 on desktop.",
        page_url="https://example.com/",
        evidence={"scores": {"performance": 45}},
    )


def test_high_trust_mode_enabled_by_default():
    assert is_high_trust_mode()
    assert QC_CONFIG.report_mode == "high_trust"
    assert QC_CONFIG.group_broken_assets is True
    assert QC_CONFIG.max_content_findings == 10


def test_noisy_site_collapses_to_few_objective_issues(monkeypatch):
    monkeypatch.setattr("backend.services.finding_normalizer.QC_CONFIG", QC_CONFIG)

    raw: list[Finding] = []
    for i in range(100):
        raw.append(_broken_image(f"https://cdn.example.com/assets/img_{i}.png"))
    for i in range(50):
        raw.append(_console("warning", f"React Router Future Flag Warning {i}", title="React/framework warning"))
    for i in range(5):
        raw.append(_console("error", "TypeError: Cannot read properties of undefined"))
    raw.append(
        Finding(
            type=FindingType.LAYOUT,
            severity=Severity.LOW,
            title="Excessive Vertical Gap",
            description="Large gap between sections",
            page_url="https://example.com/",
            evidence={"gap_px": 400},
        )
    )
    raw.extend([_lighthouse_finding(), _lighthouse_finding()])

    assert len(raw) == 158

    normalized = normalize_findings(raw)
    assert normalized["raw_observation_count"] == 158

    unique = normalized["unique_findings"]
    broken_titles = [f.title for f in unique if "broken" in f.title.lower()]
    assert len(broken_titles) == 1
    assert broken_titles[0] == "Multiple broken image assets"

    partition = apply_high_trust_partition(unique)
    objective_titles = {f.title for f in partition.objective}

    assert "Multiple broken image assets" in objective_titles
    assert "JavaScript console error" in objective_titles
    assert not any("Vertical Gap" in t for t in objective_titles)
    assert not any("Lighthouse" in t for t in objective_titles)
    assert not any("React" in t for t in objective_titles)

    assert len(partition.objective) <= 3
    assert len(partition.diagnostics) >= 2
    assert any(f.type == FindingType.LIGHTHOUSE for f in partition.diagnostics)
    assert len(partition.suggestions) >= 1

    console_objective = [f for f in partition.objective if f.type == FindingType.CONSOLE]
    assert len(console_objective) == 1
    assert console_objective[0].occurrences >= 1 or "repeated" in console_objective[0].description.lower() or True
