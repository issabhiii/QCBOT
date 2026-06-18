"""Tests for deterministic framework detection."""

import json

from backend.services import framework_detector


def _write_pkg(tmp_path, deps):
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": deps}), encoding="utf-8")


def test_detects_nextjs_over_react(tmp_path):
    _write_pkg(tmp_path, {"next": "14.0.0", "react": "18.0.0"})
    assert framework_detector.detect_framework(tmp_path) == "Next.js"


def test_detects_react(tmp_path):
    _write_pkg(tmp_path, {"react": "18.0.0"})
    assert framework_detector.detect_framework(tmp_path) == "React"


def test_detects_vite(tmp_path):
    _write_pkg(tmp_path, {"vite": "5.0.0"})
    assert framework_detector.detect_framework(tmp_path) == "Vite"


def test_detects_angular(tmp_path):
    _write_pkg(tmp_path, {"@angular/core": "17.0.0"})
    assert framework_detector.detect_framework(tmp_path) == "Angular"


def test_detects_via_config_file(tmp_path):
    (tmp_path / "next.config.js").write_text("module.exports = {}", encoding="utf-8")
    assert framework_detector.detect_framework(tmp_path) == "Next.js"


def test_detects_fastapi(tmp_path):
    (tmp_path / "requirements.txt").write_text("fastapi==0.110\nuvicorn", encoding="utf-8")
    assert framework_detector.detect_framework(tmp_path) == "FastAPI"


def test_detects_django(tmp_path):
    (tmp_path / "requirements.txt").write_text("Django>=5.0", encoding="utf-8")
    assert framework_detector.detect_framework(tmp_path) == "Django"


def test_unknown(tmp_path):
    assert framework_detector.detect_framework(tmp_path) == "Unknown"


def test_package_managers(tmp_path):
    (tmp_path / "package-lock.json").write_text("{}", encoding="utf-8")
    assert "npm" in framework_detector.detect_package_managers(tmp_path)
