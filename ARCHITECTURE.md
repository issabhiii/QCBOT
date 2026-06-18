# QA Agent — Architecture

Offline QA platform in `QCbot/`. FastAPI backend + React workspace UI. Two scan modes share the same pipeline core.

## System map

```
                    ┌─────────────────────────────────────────┐
                    │  main.py (FastAPI)                      │
                    │  GET /  → Phase 2 workspace             │
                    │  POST /test-url, /test-github  (V1)     │
                    │  POST /scan  (Phase 2 live)             │
                    └──────────────┬──────────────────────────┘
                                   │
              ┌────────────────────┼────────────────────┐
              ▼                    ▼                    ▼
     ScanService            QAOrchestrator         ReportStore
     (live + WS)            (pipeline)             (SQLite)
              │                    │
              └──────────► event_bus ◄── agents emit events
                                   │
                    ┌──────────────┴──────────────┐
                    ▼                             ▼
              URL pipeline                 GitHub pipeline
```

## URL mode

**Entry:** `POST /test-url` or `POST /scan` with `mode: "url"`.

**Flow:** `ExplorationAgent` crawls the site → `TestingAgent` runs rules → optional enrichment → normalize → report.

1. BFS crawl from seed URL (same origin, max 25 pages, depth 2 — `config.THRESHOLDS`).
2. Each page captured via `PlaywrightExplorer` (or `HttpExplorer` fallback).
3. Three viewports: desktop 1440×900, tablet 1024×768, mobile 390×844.
4. Findings: functional, network, accessibility, layout, responsive, console, broken assets, dead buttons.
5. URL mode uses `source_attribution.enrich_findings(findings, "")` — no repo, so no file attribution.

## GitHub mode

**Entry:** `POST /test-github` or `POST /scan` with `mode: "github"`.

**Flow:**

```
RepoAgent → StaticAnalysisAgent → (optional live QA) → AttributionAgent → finalize
```

1. `GitHubService.clone()` into `backend/temp_repos/`.
2. `RepoAgent.analyze()` — framework, pages, routes, components, APIs, forms.
3. `StaticAnalysisAgent` — AST/heuristic scan (`static_analyzer.py`).
4. If `package.json` has `homepage` URL → `detect_deploy_url()` → same URL pipeline as above.
5. `AttributionAgent.enrich()` maps DOM findings to source files.
6. `build_source_cache()` saves file contents for `GET /source/{report_id}`.
7. Cloned repo deleted after run (`QAOrchestrator._cleanup_repos`).

## Phase 2 workspace

**UI:** `GET /` serves `backend/static/workspace/index.html` (built from `frontend/`).

**API:**

| Endpoint | Role |
|----------|------|
| `POST /scan` | Start scan; returns `scan_id`, WebSocket URL |
| `GET /scan/{id}` | Poll state, findings, progress |
| `WS /ws/scan/{id}` | Live event stream |
| `GET /workspace/{id}` | Same UI, focused on a report |

`ScanService` wraps `QAOrchestrator`: creates `EventBus` via `scan_registry`, runs scan in a background thread, sets active bus so agents can `emit_scan_event()`.

**UI panels:** Findings, Browser Preview (screenshots + bbox overlay), Timeline, Fix Details, Progress cards.

## Deterministic QA engine

No cloud AI required. Checks are rule-based:

| Layer | Module | What it does |
|-------|--------|--------------|
| Crawl | `playwright_service.py` | Screenshots, network, console, layout JS probe |
| Rules | `testing_agent.py` | Applies thresholds from `config.py` |
| A11y | `accessibility_analyzer.py` | axe-core (if vendored) or BeautifulSoup audit |
| Layout | `visual_analyzer.py` | Overflow, vertical gaps (>250px), overlaps, clipping |
| Static | `static_analyzer.py` | Missing alt, secrets, TODOs, unused imports, duplicate keys |
| Filters | `url_filters.py`, `console_filters.py` | Skip PDFs, noisy console lines |
| Dedup | `finding_normalizer.py` | Merge repeats across pages/viewports |
| Attribution | `source_attribution.py` | Repo search for class/id/text/route matches |

## Optional Ollama verifier

**Off by default** (`QA_AI_ENABLED=false` in `config.AI_CONFIG`).

Runs in `_finalize()` **after** normalization. `ai_verifier.verify_findings()`:

- Never adds or removes findings
- Annotates up to 25 findings with `ai_verdict`: `real`, `likely_false_positive`, `uncertain`
- Calls local Ollama at `QA_OLLAMA_URL` (default `http://localhost:11434`)
- Redacts secrets before sending to LLM

Deterministic engine stays the source of truth.

## Event streaming

`event_bus.py` holds per-scan `EventBus` + `ScanState`.

**Key event types:** `scan_started`, `page_scanning`, `page_discovered`, `viewport_changed`, `screenshot_taken`, `issue_found`, `click_action`, `code_analysis`, `ai_review_*`, `report_generated`, `scan_completed`, `scan_failed`.

Emitted by: `ExplorationAgent`, `StaticAnalysisAgent`, `QAOrchestrator`, `playwright_service`, `ai_verifier`.

Frontend: `useScanWebSocket` connects to `WS /ws/scan/{scan_id}`; `useScanPoller` polls `GET /scan/{id}` every 1.5s as backup.

## Report generation

`_finalize()` in `orchestrator.py`:

1. `normalize_findings()` — dedup + counts
2. `enrich_findings_with_bboxes()` — highlight coords for UI
3. `verify_findings()` — optional AI
4. `ReportingAgent.finalize()` → `ReportGenerator`

**Outputs:**

- JSON: `backend/reports/{report_id}.json`
- HTML: `backend/reports/{report_id}.html` (Jinja2 `templates/report.html.j2`)
- SQLite row in `qa_agent.db`

**Retrieve:** `GET /report/{id}`, `GET /report/{id}/html`, `GET /reports`.

V1 endpoints support `?background=true` — fire-and-forget, poll until `status` is `completed`.

## Key config (env vars)

| Variable | Default | Effect |
|----------|---------|--------|
| `QA_MAX_PAGES` | 25 | Crawl limit |
| `QA_MAX_VERTICAL_GAP_PX` | 250 | Layout gap threshold |
| `QA_AI_ENABLED` | false | Ollama verification |
| `QA_ALLOWED_GIT_HOSTS` | github.com,… | Clone allow-list |

See `backend/config.py` for full list.
