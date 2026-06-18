"""End-to-end smoke test that runs fully offline.

* Serves a tiny site (with deliberate QA issues) from an in-process HTTP server
  and runs the **URL pipeline** through the orchestrator using the HTTP explorer
  back-end (so no browser binaries are required).
* Builds a small repository on disk and runs the **GitHub static-analysis
  pipeline** via the orchestrator (clone step bypassed with a local path).

Run with: ``python scripts/smoke_test.py``
"""

from __future__ import annotations

import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.agents.attribution_agent import AttributionAgent
from backend.agents.exploration_agent import ExplorationAgent
from backend.agents.repo_agent import RepoAgent
from backend.agents.reporting_agent import ReportingAgent
from backend.agents.static_analysis_agent import StaticAnalysisAgent
from backend.database import ReportStore
from backend.models import Report, RunMode, RunStatus
from backend.orchestrator import QAOrchestrator
from backend.services.playwright_service import HttpExplorer

PAGES = {
    "/": """<!doctype html><html><head></head><body>
        <h1>Home</h1>
        <img src="/logo.png">
        <form><input type="text" name="q"></form>
        <a href="/about">About</a> <a href="/missing">Broken</a>
    </body></html>""",
    "/about": """<!doctype html><html lang="en"><head><title>About</title></head>
        <body><h1>About</h1><a href="/">Home</a></body></html>""",
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # silence
        pass

    def do_GET(self):
        body = PAGES.get(self.path)
        if body is None:
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"not found")
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body.encode())


def run_url_pipeline(tmp_store: ReportStore) -> Report:
    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        orch = QAOrchestrator(
            store=tmp_store,
            exploration_agent=ExplorationAgent(explorer_factory=HttpExplorer),
        )
        report = orch.run_url(f"http://127.0.0.1:{port}/")
    finally:
        server.shutdown()
    return report


def run_github_pipeline(tmp_path: Path, tmp_store: ReportStore) -> Report:
    (tmp_path / "package.json").write_text('{"dependencies": {"next": "14"}}', encoding="utf-8")
    (tmp_path / "pages").mkdir()
    (tmp_path / "pages" / "index.tsx").write_text(
        'export default function Home() {\n'
        '  // TODO: add tests\n'
        '  const apiKey = "sk_live_ABCD1234efgh5678";\n'
        '  return <img src="/a.png" />;\n'
        '}\n',
        encoding="utf-8",
    )

    orch = QAOrchestrator(store=tmp_store, cleanup_repos=False)
    # Bypass clone: analyse local path then enrich via attribution agent.
    report = orch.create_pending(RunMode.GITHUB, str(tmp_path))
    analysis = RepoAgent().analyze_local(tmp_path)
    report.repo_analysis = analysis
    findings = StaticAnalysisAgent().run(tmp_path)
    report.findings = AttributionAgent().enrich(findings, tmp_path, analysis)
    report.status = RunStatus.COMPLETED
    ReportingAgent(store=tmp_store).finalize(report)
    return report


def main() -> int:
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        store = ReportStore(db_path=tmp / "smoke.db")

        print("== URL pipeline ==")
        url_report = run_url_pipeline(store)
        print(f"status={url_report.status.value} pages={len(url_report.pages)} "
              f"findings={len(url_report.findings)}")
        print("summary:", url_report.summary())
        assert url_report.status == RunStatus.COMPLETED, "URL run did not complete"
        assert url_report.pages, "no pages captured"
        assert any(f.type.value == "network" for f in url_report.findings), "expected a 404 finding"
        assert any(f.type.value == "accessibility" for f in url_report.findings), "expected a11y findings"
        assert all(f.root_cause for f in url_report.findings), "URL findings need root_cause"
        assert all(f.suggested_fix for f in url_report.findings), "URL findings need suggested_fix"
        assert Path(url_report.json_path).is_file(), "JSON report missing"
        assert Path(url_report.html_path).is_file(), "HTML report missing"
        print("URL report html:", url_report.html_path)

        print("\n== GitHub pipeline ==")
        repo_dir = tmp / "repo"
        repo_dir.mkdir()
        gh_report = run_github_pipeline(repo_dir, store)
        print(f"framework={gh_report.repo_analysis.framework} "
              f"pages={gh_report.repo_analysis.pages} findings={len(gh_report.findings)}")
        print("summary:", gh_report.summary())
        assert gh_report.repo_analysis.framework == "Next.js"
        assert any(f.title == "Possible hardcoded secret" for f in gh_report.findings)
        assert any(f.title == "Missing alt attribute on image" for f in gh_report.findings)
        assert all(f.root_cause for f in gh_report.findings), "GitHub findings need root_cause"
        assert all(f.suggested_fix for f in gh_report.findings), "GitHub findings need suggested_fix"
        secret = next(f for f in gh_report.findings if f.title == "Possible hardcoded secret")
        assert secret.attribution_confidence and secret.attribution_confidence >= 0.9
        assert secret.before_after_example
        assert Path(gh_report.html_path).is_file()
        print("GitHub report html:", gh_report.html_path)

    print("\nSMOKE TEST PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
