"""API-level tests using FastAPI's TestClient (no network/browser)."""

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.models import Report, RunMode, RunStatus


@pytest.fixture()
def client():
    return TestClient(main.app)


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert "playwright_available" in body
    assert "git_available" in body


def test_root(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers.get("content-type", "")
    assert "QA Agent" in resp.text


def test_api_info(client):
    resp = client.get("/api")
    assert resp.status_code == 200
    assert "/test-url" in resp.json()["endpoints"]


def test_report_not_found(client):
    assert client.get("/report/does-not-exist").status_code == 404


def test_reports_list(client):
    resp = client.get("/reports")
    assert resp.status_code == 200
    assert "reports" in resp.json()


def test_test_url_validation(client):
    resp = client.post("/test-url", json={"url": "not-a-url"})
    assert resp.status_code == 422


def test_test_github_validation(client):
    resp = client.post("/test-github", json={"repo_url": ""})
    assert resp.status_code == 422


def test_test_url_invokes_orchestrator(client, monkeypatch):
    captured = {}

    def fake_run_url(url, report):
        captured["url"] = url
        report.status = RunStatus.COMPLETED
        return report

    monkeypatch.setattr(main.orchestrator, "run_url", fake_run_url)
    resp = client.post("/test-url", json={"url": "https://example.com"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["mode"] == "url"
    assert body["status"] == "completed"
    assert body["json_url"] == f"/report/{body['report_id']}"
    assert captured["url"] == "https://example.com"


def test_test_github_background(client, monkeypatch):
    def fake_run_github(repo_url, report):  # should be scheduled, not awaited inline
        report.status = RunStatus.COMPLETED
        return report

    monkeypatch.setattr(main.orchestrator, "run_github", fake_run_github)
    resp = client.post("/test-github?background=true", json={"repo_url": "https://github.com/a/b"})
    assert resp.status_code == 200
    assert resp.json()["mode"] == "github"
