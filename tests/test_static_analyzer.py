"""Tests for the static code analyzer."""

from backend.models import FindingType, Severity
from backend.services import static_analyzer


def _titles(findings):
    return {f.title for f in findings}


def test_detects_todo_comment(tmp_path):
    (tmp_path / "a.py").write_text("# TODO: refactor this\nx = 1\nprint(x)\n", encoding="utf-8")
    findings = static_analyzer.analyze_repository(tmp_path)
    assert any("TODO" in f.title for f in findings)


def test_detects_hardcoded_secret(tmp_path):
    (tmp_path / "c.py").write_text('api_key = "sk_live_ABCD1234efgh5678"\n', encoding="utf-8")
    findings = static_analyzer.analyze_repository(tmp_path)
    secrets = [f for f in findings if f.title == "Possible hardcoded secret"]
    assert secrets and secrets[0].severity == Severity.CRITICAL


def test_ignores_env_placeholder(tmp_path):
    (tmp_path / "d.py").write_text('api_key = os.environ["API_KEY"]\n', encoding="utf-8")
    findings = static_analyzer.analyze_repository(tmp_path)
    assert not any(f.title == "Possible hardcoded secret" for f in findings)


def test_detects_unused_import(tmp_path):
    (tmp_path / "e.py").write_text("import os\nprint('hi')\n", encoding="utf-8")
    findings = static_analyzer.analyze_repository(tmp_path)
    assert any(f.title == "Unused import" for f in findings)


def test_detects_dead_code(tmp_path):
    code = "def f():\n    return 1\n    print('never')\n"
    (tmp_path / "g.py").write_text(code, encoding="utf-8")
    findings = static_analyzer.analyze_repository(tmp_path)
    assert any(f.title == "Unreachable (dead) code" for f in findings)


def test_detects_missing_alt(tmp_path):
    (tmp_path / "h.jsx").write_text('export default () => <img src="/a.png" />\n', encoding="utf-8")
    findings = static_analyzer.analyze_repository(tmp_path)
    assert any(f.title == "Missing alt attribute on image" for f in findings)


def test_alt_present_no_finding(tmp_path):
    (tmp_path / "i.jsx").write_text('const A = () => <img src="/a.png" alt="logo" />\n', encoding="utf-8")
    findings = static_analyzer.analyze_repository(tmp_path)
    assert not any(f.title == "Missing alt attribute on image" for f in findings)


def test_detects_missing_form_label(tmp_path):
    (tmp_path / "j.tsx").write_text('const F = () => <input type="text" />\n', encoding="utf-8")
    findings = static_analyzer.analyze_repository(tmp_path)
    assert any(f.title == "Missing form label" for f in findings)


def test_detects_duplicate_keys(tmp_path):
    code = 'const L = () => [<li key="a">1</li>, <li key="a">2</li>]\n'
    (tmp_path / "k.jsx").write_text(code, encoding="utf-8")
    findings = static_analyzer.analyze_repository(tmp_path)
    assert any(f.title == "Duplicate React key" for f in findings)


def test_all_findings_are_static_code_type(tmp_path):
    (tmp_path / "l.py").write_text("# TODO x\nimport sys\nprint('ok')\n", encoding="utf-8")
    findings = static_analyzer.analyze_repository(tmp_path)
    assert all(f.type == FindingType.STATIC_CODE for f in findings)
    assert all(f.file for f in findings)
