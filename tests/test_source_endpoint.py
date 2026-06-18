"""Tests for source endpoint path traversal protection."""

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.services.source_snippets import read_source_file, _safe_path


@pytest.fixture()
def client():
    return TestClient(main.app)


def test_source_endpoint_requires_github_mode(client):
    # Store a url-mode report
    main.store.save({
        "report_id": "url-only-test",
        "mode": "url",
        "target": "http://x",
        "status": "completed",
        "created_at": "2026-01-01T00:00:00Z",
        "findings": [],
        "summary": {},
    })
    resp = client.get("/source/url-only-test?file=src/App.tsx")
    assert resp.status_code == 400


def test_source_path_traversal_blocked(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "src").mkdir()
    (root / "src" / "app.tsx").write_text("export default 1", encoding="utf-8")

    assert _safe_path(root, "src/app.tsx") is not None
    assert _safe_path(root, "../../etc/passwd") is None
    assert _safe_path(root, "..\\..\\windows\\system32") is None


def test_read_from_cache():
    content = read_source_file(None, {"src/Home.tsx": "const x = 1"}, "src/Home.tsx")
    assert content == "const x = 1"
