"""Tests for GitHub mode deployment URL discovery."""

import json
import sys
from pathlib import Path

from backend.services import deployment_discovery as dd
from backend.services import source_attribution as sa


def _mock_verify_ok(url: str):
    return True, None


def _mock_verify_fail(url: str):
    return False, "HTTP 404"


class _FakeResponse:
    def __init__(self, status_code=200, content_type="text/html", text="<html><body>Hello deployed site content here</body></html>"):
        self.status_code = status_code
        self.headers = {"content-type": content_type}
        self.text = text


class _FakeClient:
    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def get(self, url, headers=None):
        if "invalid.example" in url:
            return _FakeResponse(status_code=404, text="not found")
        if "github.io/missing" in url:
            return _FakeResponse(text="There isn't a GitHub Pages site here")
        return _FakeResponse()


def test_qa_agent_manifest_selected(tmp_path, monkeypatch):
    monkeypatch.setattr(dd, "verify_deployment_url", _mock_verify_ok)
    (tmp_path / "qa-agent.json").write_text(
        json.dumps(
            {
                "deployment_url": "https://issabhiii.github.io/ooredoo-bad-website/",
                "name": "Benchmark",
                "type": "github_pages",
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "package.json").write_text(
        '{"homepage":"http://localhost:5173"}', encoding="utf-8"
    )

    result = dd.discover_deployment(tmp_path, repo_url="https://github.com/user/repo")
    assert result.runtime_scan_enabled is True
    assert result.selected_url == "https://issabhiii.github.io/ooredoo-bad-website/"
    assert result.method == "qa-agent.json"
    assert result.manifest_found is True


def test_package_json_homepage_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(dd, "verify_deployment_url", _mock_verify_ok)
    (tmp_path / "package.json").write_text(
        '{"homepage":"https://myapp.vercel.app"}', encoding="utf-8"
    )

    result = dd.discover_deployment(tmp_path)
    assert result.runtime_scan_enabled is True
    assert result.selected_url == "https://myapp.vercel.app/"
    assert result.method == "package.json:homepage"


def test_github_pages_inferred_url(tmp_path, monkeypatch):
    monkeypatch.setattr(dd, "verify_deployment_url", _mock_verify_ok)

    result = dd.discover_deployment(
        tmp_path,
        repo_url="https://github.com/issabhiii/ooredoo-bad-website.git",
    )
    assert result.runtime_scan_enabled is True
    assert result.selected_url == "https://issabhiii.github.io/ooredoo-bad-website/"
    assert result.method == "github_pages_inferred"


def test_invalid_deployment_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(dd, "verify_deployment_url", _mock_verify_fail)
    (tmp_path / "qa-agent.json").write_text(
        json.dumps({"deployment_url": "https://invalid.example/"}),
        encoding="utf-8",
    )

    result = dd.discover_deployment(tmp_path)
    assert result.runtime_scan_enabled is False
    assert result.selected_url is None
    assert result.verification_status == "all_rejected"


def test_localhost_not_used_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(dd, "verify_deployment_url", _mock_verify_ok)
    (tmp_path / "package.json").write_text(
        '{"homepage":"http://localhost:5173"}', encoding="utf-8"
    )

    result = dd.discover_deployment(tmp_path)
    assert result.runtime_scan_enabled is False
    assert any(c["status"] == "skipped_localhost" for c in result.candidates_checked)


def test_localhost_used_when_env_allows(tmp_path, monkeypatch):
    monkeypatch.setenv("QA_ALLOW_LOCALHOST_DEPLOYMENT", "true")
    monkeypatch.setattr(dd, "verify_deployment_url", _mock_verify_ok)
    (tmp_path / "package.json").write_text(
        '{"homepage":"http://localhost:5173"}', encoding="utf-8"
    )

    result = dd.discover_deployment(tmp_path)
    assert result.runtime_scan_enabled is True
    assert result.selected_url == "http://localhost:5173/"


def test_no_deployment_static_only(tmp_path, monkeypatch):
    monkeypatch.setattr(dd, "verify_deployment_url", _mock_verify_fail)
    events = []
    monkeypatch.setattr(dd, "emit_scan_event", lambda *a, **k: events.append(a[0]))

    result = dd.discover_deployment(tmp_path, repo_url="https://github.com/user/nosite")
    assert result.runtime_scan_enabled is False
    assert "Static analysis only" in (result.message or "")
    assert "deployment_discovery_failed" in events


def test_parse_github_owner_repo_normalizes_git_suffix():
    assert dd.parse_github_owner_repo("https://github.com/ooredoo/bad-site.git") == (
        "ooredoo",
        "bad-site",
    )
    assert dd.parse_github_owner_repo("https://github.com/ooredoo/bad-site/") == (
        "ooredoo",
        "bad-site",
    )


def test_cname_custom_domain(tmp_path, monkeypatch):
    monkeypatch.setattr(dd, "verify_deployment_url", _mock_verify_ok)
    (tmp_path / "CNAME").write_text("www.example.com\n", encoding="utf-8")

    candidates, _ = dd.discover_candidates(tmp_path)
    assert any(c.method == "CNAME" and "www.example.com" in c.url for c in candidates)


def test_verify_deployment_rejects_github_pages_missing(monkeypatch):
    monkeypatch.setitem(
        sys.modules,
        "httpx",
        type("M", (), {"Client": _FakeClient, "TimeoutException": TimeoutError}),
    )
    ok, reason = dd.verify_deployment_url("https://user.github.io/missing/")
    assert ok is False
    assert reason


def test_verify_deployment_accepts_html(monkeypatch):
    monkeypatch.setitem(
        sys.modules,
        "httpx",
        type("M", (), {"Client": _FakeClient, "TimeoutException": TimeoutError}),
    )
    ok, reason = dd.verify_deployment_url("https://example.com/")
    assert ok is True
    assert reason is None


def test_detect_deploy_url_wrapper(tmp_path, monkeypatch):
    monkeypatch.setattr(dd, "verify_deployment_url", _mock_verify_ok)
    (tmp_path / "package.json").write_text(
        '{"homepage": "https://myapp.vercel.app"}', encoding="utf-8"
    )
    assert sa.detect_deploy_url(tmp_path) == "https://myapp.vercel.app/"


def test_deployment_events_emitted(tmp_path, monkeypatch):
    monkeypatch.setattr(dd, "verify_deployment_url", _mock_verify_ok)
    events = []
    monkeypatch.setattr(dd, "emit_scan_event", lambda *a, **k: events.append(a[0]))
    (tmp_path / "qa-agent.json").write_text(
        json.dumps({"deployment_url": "https://deployed.example/"}),
        encoding="utf-8",
    )

    dd.discover_deployment(tmp_path)
    assert "deployment_discovery_started" in events
    assert "deployment_candidate_found" in events
    assert "deployment_candidate_verified" in events
    assert "deployment_url_selected" in events


def test_manifest_priority_over_homepage(tmp_path, monkeypatch):
    calls = []

    def track(url):
        calls.append(url)
        return True, None

    monkeypatch.setattr(dd, "verify_deployment_url", track)
    (tmp_path / "qa-agent.json").write_text(
        json.dumps({"deployment_url": "https://manifest.example/"}),
        encoding="utf-8",
    )
    (tmp_path / "package.json").write_text(
        '{"homepage":"https://homepage.example/"}', encoding="utf-8"
    )

    result = dd.discover_deployment(tmp_path)
    assert result.method == "qa-agent.json"
    assert calls[0] == "https://manifest.example/"
