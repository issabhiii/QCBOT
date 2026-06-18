"""Tests for repository structure discovery."""

from backend.agents.repo_agent import RepoAgent


def _make_file(root, rel, content=""):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_nextjs_pages_router(tmp_path):
    _make_file(tmp_path, "package.json", '{"dependencies": {"next": "14"}}')
    _make_file(tmp_path, "pages/index.tsx", "export default () => <div/>")
    _make_file(tmp_path, "pages/about.tsx", "export default () => <div/>")
    _make_file(tmp_path, "pages/api/health.ts", "export default () => {}")

    analysis = RepoAgent().analyze_local(tmp_path)
    assert analysis.framework == "Next.js"
    assert "/" in analysis.pages
    assert "/about" in analysis.pages
    assert "/api/health" in analysis.apis


def test_components_and_forms(tmp_path):
    _make_file(tmp_path, "package.json", '{"dependencies": {"react": "18"}}')
    _make_file(tmp_path, "src/components/Button.tsx", "export const Button = () => <button/>")
    _make_file(tmp_path, "src/components/ContactForm.tsx", "export const F = () => <form><input/></form>")

    analysis = RepoAgent().analyze_local(tmp_path)
    assert any("Button" in c for c in analysis.components)
    assert any(f.name == "ContactForm" for f in analysis.forms)


def test_fastapi_routes(tmp_path):
    _make_file(tmp_path, "requirements.txt", "fastapi\nuvicorn")
    _make_file(
        tmp_path,
        "app/main.py",
        '@app.get("/items")\ndef items():\n    return []\n@app.post("/items")\ndef create():\n    return {}\n',
    )
    analysis = RepoAgent().analyze_local(tmp_path)
    assert analysis.framework == "FastAPI"
    assert "/items" in analysis.apis


def test_django_urls(tmp_path):
    _make_file(tmp_path, "requirements.txt", "Django")
    _make_file(
        tmp_path,
        "myapp/urls.py",
        'from django.urls import path\nurlpatterns = [path("home/", view)]\n',
    )
    analysis = RepoAgent().analyze_local(tmp_path)
    assert any("home" in a for a in analysis.apis)
