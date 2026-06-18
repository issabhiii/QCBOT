"""Full-fidelity browser smoke test (requires Playwright chromium).

Serves a page with deliberate layout issues (horizontal overflow + a large
vertical gap + an image without alt) and runs the default URL pipeline, which
uses the Playwright explorer. Verifies screenshots and layout findings.
"""

from __future__ import annotations

import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.orchestrator import QAOrchestrator
from backend.services.playwright_service import PlaywrightExplorer

PAGE = """<!doctype html><html><head><meta name=viewport content="width=device-width">
<title>Layout Test</title></head>
<body style="margin:0">
  <section style="height:120px;background:#eee">Top</section>
  <div style="height:600px"></div>
  <section style="height:120px;background:#ddd">After big gap</section>
  <div style="width:2200px;height:50px;background:#f99">Too wide - overflow</div>
  <img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=">
</body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(PAGE.encode())


def main() -> int:
    if not PlaywrightExplorer.is_available():
        print("Playwright not available; skipping.")
        return 0

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        report = QAOrchestrator().run_url(f"http://127.0.0.1:{port}/")
    finally:
        server.shutdown()

    print("status:", report.status.value)
    print("summary:", report.summary())
    titles = sorted({f.title for f in report.findings})
    print("finding titles:", titles)

    page = report.pages[0]
    shots = [vp.screenshot for vp in page.viewports if vp.screenshot]
    print(f"viewports captured: {len(page.viewports)}, screenshots: {len(shots)}")
    for s in shots:
        p = Path("backend/screenshots") / s
        print("  screenshot exists:", p.is_file(), s)

    assert report.status.value == "completed"
    assert any("Horizontal overflow" in t or "extends beyond" in t for t in titles), "no overflow finding"
    assert any("Vertical Gap" in t for t in titles), "no vertical-gap finding"
    assert shots, "no screenshots captured"
    print("\nBROWSER SMOKE TEST PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
