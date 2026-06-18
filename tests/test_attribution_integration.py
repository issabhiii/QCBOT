"""Integration test: browser findings attributed to matching repo source."""

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from backend.agents.repo_agent import RepoAgent
from backend.agents.testing_agent import TestingAgent
from backend.services.playwright_service import HttpExplorer
from backend.services.source_attribution import enrich_findings


PAGE_HTML = """<!doctype html><html><head><title>Contact</title></head><body>
<section class="mt-96 py-20 contact-hero">
  <h2>Contact Us Today</h2>
  <img src="/logo.png" class="hero-logo">
  <input type="email" name="email">
</section>
<div class="w-[2200px] overflow-banner">Too wide - overflow</div>
</body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(PAGE_HTML.encode())


def test_browser_findings_attributed_to_repo(tmp_path):
    (tmp_path / "package.json").write_text('{"dependencies": {"react": "18"}}', encoding="utf-8")
    comp = tmp_path / "src" / "components"
    comp.mkdir(parents=True)
    (comp / "ContactSection.tsx").write_text(
        'export function ContactSection() {\n'
        '  return (\n'
        '    <section className="mt-96 py-20 contact-hero">\n'
        '      <h2>Contact Us Today</h2>\n'
        '      <img src="/logo.png" className="hero-logo" />\n'
        '      <input type="email" name="email" />\n'
        '    </section>\n'
        '  );\n'
        '}\n',
        encoding="utf-8",
    )
    (comp / "WideBanner.tsx").write_text(
        'export const WideBanner = () => (\n'
        '  <div className="w-[2200px] overflow-banner">Too wide - overflow</div>\n'
        ');\n',
        encoding="utf-8",
    )

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    explorer = HttpExplorer()
    explorer.start()
    try:
        page = explorer.capture_page(f"http://127.0.0.1:{port}/", "attrib-test")
        findings = TestingAgent().run([page])
        analysis = RepoAgent().analyze_local(tmp_path)
        enriched = enrich_findings(findings, tmp_path, analysis)
    finally:
        explorer.stop()
        server.shutdown()

    assert enriched, "expected browser findings"

    a11y = [f for f in enriched if f.type.value == "accessibility"]
    assert a11y, "expected accessibility findings"
    assert a11y[0].suggested_fix
    assert a11y[0].before_after_example

    attributed = [f for f in enriched if f.likely_file and f.attribution_confidence]
    assert attributed, "expected attributed findings"

    contact_hits = [f for f in attributed if "ContactSection" in f.likely_file]
    assert contact_hits, "expected ContactSection attribution"
