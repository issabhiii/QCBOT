# QA Agent

**Autonomous Website & Repository Testing Platform**

QA Agent is an agentic, **fully offline** QA automation platform. Given a public
URL or a GitHub repository it automatically discovers pages, executes a battery
of deterministic checks (functional, network, accessibility, layout, responsive,
console and static-code), and produces a professional, developer-ready QA report
in both JSON and HTML.

> No OpenAI, Claude, LangChain or any paid AI service is used. All analysis is
> deterministic: browser automation, DOM inspection, AST/heuristic static
> analysis and rule-based testing. The architecture leaves a clean seam for an
> optional AI layer to be added later (see *Extending* below).

---

## Architecture

```
backend/
  main.py                 FastAPI app & HTTP endpoints
  orchestrator.py         Wires the 5 agents into URL / GitHub pipelines
  config.py               Paths, viewports, thresholds (env-overridable)
  models.py               Domain dataclasses + Pydantic API schemas
  database.py             SQLite report store
  logging_config.py       Shared logging

  agents/
    repo_agent.py             Agent 1 - clone + framework + structure discovery
    exploration_agent.py      Agent 2 - crawl + capture (Playwright/HTTP)
    testing_agent.py          Agent 3 - rule-based test execution
    static_analysis_agent.py  Agent 4 - source-code analysis (GitHub mode)
    reporting_agent.py        Agent 5 - JSON + HTML report generation

  services/
    github_service.py         git cloning (GitPython)
    framework_detector.py     framework detection
    playwright_service.py     browser automation + HTTP fallback
    static_analyzer.py        AST/heuristic code analysis
    accessibility_analyzer.py axe-core mapping + offline DOM audit
    visual_analyzer.py        layout-metric probing & interpretation
    report_generator.py       Jinja2 rendering

  templates/report.html.j2
  reports/  screenshots/  temp_repos/  vendor/
tests/
```

Each agent owns one pipeline stage and depends only on the stateless `services`
and the pure-Python `models`, which keeps every module independently
unit-testable.

---

## Live journey tests (instruction DSL)

URL scans can include a **multi-line instruction script** in the workspace UI (or via API):

```
goto https://www.ooredoo.qa/web/en/otv-deviceless/
swipe selector=.carousel direction=left ms=300
click text=Learn More expect_navigation=true
checkpoint
```

- **Watch browser** — enabled by default locally (`QA_HEADLESS=false`). A visible Chromium window opens during journey steps.
- **Evidence** — each journey records video (`/evidence/{scan_id}/video.webm`), Playwright trace, and per-step screenshots.
- **Geometry validation** — `swipe` actions must move content by ≥ `QA_SWIPE_MIN_DELTA_PX` (default 50px) or the step fails.

| Variable | Default | Meaning |
|----------|---------|---------|
| `QA_HEADLESS` | `false` | Headless browser (set `true` in Docker/CI) |
| `QA_SLOW_MO_MS` | `75` | Slow-motion delay so actions are visible |
| `QA_SWIPE_MIN_DELTA_PX` | `50` | Minimum horizontal movement to pass swipe |
| `GITHUB_TOKEN` | — | Required to fetch private PR diffs |

### GitHub PR webhook

```
POST /api/webhook/github
```

Add a `qcbot` fenced block in the PR body:

```yaml
target_url: https://staging.example.com
viewport_mode: desktop
custom_instructions: |
  swipe selector=.hero direction=left
  click text=Get Started
```

The bot fetches the PR diff, maps changed files to DOM locators, runs the full QC pipeline + journey tests, and streams events to `/ws/scan/{id}`.

---

## Quick start

```bash
cd QCbot

# 1. create & activate a virtual environment
python -m venv .venv
.venv\Scripts\activate            # Windows
# source .venv/bin/activate       # macOS/Linux

# 2. install dependencies
pip install -r requirements.txt

# 3. (recommended) install the Playwright browser for full-fidelity testing
python -m playwright install chromium

# 4. run the API
uvicorn backend.main:app --reload
```

Open **http://localhost:8000** for the **Phase 2 Interactive QA Workspace** (live scan,
findings panel, browser preview, timeline). V1 JSON/HTML reports remain at
`/report/{id}`.

API docs: <http://localhost:8000/docs>

If Playwright/Chromium is not installed, the exploration agent automatically
falls back to an HTTP crawler (no screenshots/console/layout metrics, but
titles, status codes, link discovery and the offline accessibility audit still
work).

---

## API

### Test a live URL

```bash
curl -X POST http://localhost:8000/test-url \
  -H "Content-Type: application/json" \
  -d '{"url": "https://example.com"}'
```

### Test a GitHub repository

```bash
curl -X POST http://localhost:8000/test-github \
  -H "Content-Type: application/json" \
  -d '{"repo_url": "https://github.com/company/project"}'
```

### Retrieve a report

```
GET /report/{report_id}        # JSON
GET /report/{report_id}/html   # rendered HTML
GET /reports                   # recent runs
```

Long runs can be backgrounded with `?background=true`; poll the report endpoint
for status (`pending` -> `running` -> `completed`/`failed`).

---

## Phase 2 — Interactive QA Workspace

The workspace at `GET /` provides a live, split-pane testing experience:

| Panel | Purpose |
|-------|---------|
| **Live Findings** | Filterable finding cards with severity, type, AI verdict badges |
| **Browser Preview** | Latest Playwright screenshots with yellow highlight overlays |
| **Timeline** | Real-time activity feed (page scans, viewport changes, clicks, issues) |
| **Fix Details** | Root cause, suggested fix, before/after code, source attribution |

### Start a live scan

```bash
curl -X POST http://localhost:8000/scan \
  -H "Content-Type: application/json" \
  -d '{"mode": "url", "target": "http://127.0.0.1:5173/"}'
```

Response includes `scan_id`, `events_url` (`/ws/scan/{id}`), and `workspace_url`.

### Poll scan state

```
GET /scan/{scan_id}
```

### WebSocket event stream

```
WS /ws/scan/{scan_id}
```

Events are JSON: `scan_started`, `page_scanning`, `viewport_changed`,
`screenshot_taken`, `issue_found`, `click_action`, `code_analysis`,
`report_generated`, `scan_completed`, `scan_failed`.

### Build the frontend

```bash
cd frontend
npm install
npm run build    # outputs to backend/static/workspace/
```

During development, run `npm run dev` in `frontend/` (proxies API to :8000).

### Optional AI verification (Ollama)

Disabled by default. When enabled, annotates normalized findings only:

| Variable | Default | Meaning |
|----------|---------|---------|
| `QA_AI_ENABLED` | `false` | Enable local LLM verification |
| `QA_AI_PROVIDER` | `ollama` | Provider name |
| `QA_AI_MODEL` | `qwen2.5-coder:7b` | Model for verification |
| `QA_OLLAMA_URL` | `http://localhost:11434` | Ollama API base URL |
| `QA_AI_TIMEOUT_SECONDS` | `30` | Per-finding Ollama timeout |
| `QA_AI_MAX_FINDINGS` | `25` | Max findings reviewed per scan |

Verdicts: `real`, `likely_false_positive`, `uncertain` — shown as badges in the UI.

### Source code viewer (GitHub mode)

```
GET /source/{report_id}?file=src/pages/HomePage.tsx
```

Uses cached `source_cache` from the report (repo is cleaned up after scan).

V1 endpoints (`POST /test-url`, `POST /test-github`, `GET /report/{id}`) are unchanged.

---

## What it detects

| Category       | Examples |
|----------------|----------|
| Functional     | page load failures, slow loads, missing titles |
| Network        | 404/500, failed requests, slow APIs, failed assets |
| Accessibility  | missing alt/labels, contrast, keyboard (axe-core) + offline DOM audit |
| Layout         | horizontal overflow, **excessive vertical gaps (>250px)** |
| Responsive     | off-screen, clipped & overlapping elements across 3 viewports |
| Console        | JS errors, React warnings, hydration errors |
| Static code    | missing alt, unused vars/imports, duplicate keys, TODOs, hardcoded secrets, dead code |

Viewports tested: **Desktop 1440x900**, **Tablet 1024x768**, **Mobile 390x844**.

---

## Source attribution & fix recommendations (GitHub mode)

When a repository is cloned, every finding is enriched with:

| Field | Description |
|-------|-------------|
| `likely_file` / `likely_line` | Best-match source location from repo search |
| `likely_component` | Component name derived from file path |
| `attribution_confidence` | 0–1 score based on matched signals |
| `matched_on` | What matched: `className`, `id`, `text snippet`, `route`, `tailwind`, … |
| `root_cause` | Deterministic explanation of why the issue occurred |
| `suggested_fix` | Concrete remediation guidance |
| `before_after_example` | Code snippet showing the fix (when applicable) |

Attribution searches the repo for className values, CSS classes, ids, component
names, text snippets, route/page files, and Tailwind utilities (`mt-96`,
`w-[600px]`, `min-h-screen`, etc.). GitHub mode discovers a deployed website
URL (see below) and runs live browser QA against it, attributing DOM findings
back to source.

### Deployment URL discovery (GitHub mode)

After static analysis, GitHub mode looks for a **deployed** website URL to run
runtime/browser QA. Add a repo manifest at the root:

```json
{
  "deployment_url": "https://issabhiii.github.io/ooredoo-bad-website/",
  "name": "Ooredoo Bad Website Benchmark",
  "type": "github_pages"
}
```

Discovery priority:

1. `qa-agent.json` → `deployment_url`
2. `package.json` → `homepage`
3. `CNAME` (custom GitHub Pages domain)
4. Inferred GitHub Pages URL (`https://{owner}.github.io/{repo}/`)
5. Vercel / Netlify config heuristics
6. `localhost` only when `QA_ALLOW_LOCALHOST_DEPLOYMENT=true`

Each candidate is verified (HTTP 200, HTML body, not a GitHub 404/repo page)
before use. If no valid deployment URL is found, the run completes with **static
analysis only** — it will not scan `http://localhost:5173` by default.


## Configuration

All thresholds are environment-overridable (see `backend/config.py`), e.g.:

| Variable | Default | Meaning |
|----------|---------|---------|
| `QA_MAX_PAGES` | 25 | max pages crawled per run |
| `QA_MAX_DEPTH` | 2 | max crawl depth |
| `QA_SLOW_LOAD_MS` | 4000 | slow page-load threshold |
| `QA_MAX_VERTICAL_GAP_PX` | 250 | excessive vertical gap threshold |
| `QA_ALLOWED_GIT_HOSTS` | github.com,gitlab.com,bitbucket.org | clone allow-list |
| `QA_ALLOW_LOCALHOST_DEPLOYMENT` | false | allow localhost deploy URLs in GitHub mode |
| `QA_DEPLOY_PROBE_TIMEOUT_SECONDS` | 15 | deployment URL verification timeout |

---

## Testing

```bash
pytest -q
```

The suite covers the deterministic core (framework detection, static analysis,
layout interpretation, accessibility audit, repo structure discovery, testing
rules, models and the SQLite store) and runs without a browser or network.

---

## Deploying to Ubuntu / AWS

For production on an Ubuntu server (EC2, etc.):

1. Clone this repo on the server.
2. Copy `.env.example` → `.env` and set secrets (`GITHUB_TOKEN`, etc.).
3. Run: `docker compose -f docker-compose.prod.yml up -d --build`

Full instructions (Docker install, Nginx TLS, volumes, updates): **[DEPLOY.md](DEPLOY.md)**

After updates: `bash scripts/deploy-update.sh`

---

## Accessibility engine (axe-core)

For the highest-fidelity accessibility audit, vendor `axe.min.js` into
`backend/vendor/` (see `backend/vendor/README.md`). When absent, the built-in
BeautifulSoup audit is used so the platform always works offline.

---

## Extending with an AI layer

The orchestrator is the single integration seam. An AI component could later:

* prioritise/cluster findings (consume `Report.findings`),
* synthesise richer test plans from `RepoAnalysis`,
* summarise reports in natural language.

Because agents emit structured `Finding` dataclasses and never call the network
themselves, an AI layer can be added without refactoring the pipeline.
