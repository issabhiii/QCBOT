"""Smoke checks for the built Phase 2 workspace frontend."""

from pathlib import Path

from backend.config import BACKEND_DIR


def test_workspace_build_exists():
    index = BACKEND_DIR / "static" / "workspace" / "index.html"
    assert index.is_file(), "Run: cd frontend && npm run build"
    html = index.read_text(encoding="utf-8")
    assert "QA Agent" in html
    assert 'id="root"' in html


def test_workspace_assets_built():
    assets = BACKEND_DIR / "static" / "workspace" / "assets"
    assert assets.is_dir()
    css_files = list(assets.glob("*.css"))
    js_files = list(assets.glob("*.js"))
    assert css_files
    assert js_files
