# Module Guide

Quick reference: purpose, I/O, key symbols, callers, dependencies, and what breaks if you change it.

---

## Backend — entry & core

### `backend/main.py`
| | |
|--|--|
| **Purpose** | FastAPI app, routes, static mounts |
| **Inputs** | HTTP/WebSocket requests |
| **Outputs** | JSON, HTML, file responses |
| **Key symbols** | `app`, `orchestrator`, `scan_service`, `store` |
| **Called by** | uvicorn |
| **Calls** | `QAOrchestrator`, `ScanService`, `ReportStore`, `scan_registry` |
| **Break if changed** | Endpoint paths, WS protocol, static mount paths break UI and API clients |

### `backend/orchestrator.py` — `QAOrchestrator`
| | |
|--|--|
| **Purpose** | Wires agents into URL/GitHub pipelines |
| **Inputs** | URL or repo URL, optional pending `Report` |
| **Outputs** | Completed `Report` |
| **Methods** | `create_pending()`, `run_url()`, `run_github()`, `_finalize()` |
| **Called by** | `main.py`, `ScanService` |
| **Calls** | All agents, `normalize_findings`, `verify_findings`, `enrich_findings_with_bboxes`, `event_bus` |
| **Break if changed** | Pipeline order, finalize steps, or event emission breaks workspace + reports |

### `backend/models.py`
| | |
|--|--|
| **Purpose** | Domain dataclasses + Pydantic API schemas |
| **Key types** | `Finding`, `PageCapture`, `Report`, `RepoAnalysis`, `ScanRequest` |
| **Called by** | Every agent and service |
| **Break if changed** | `Finding.to_dict()` shape breaks frontend, HTML template, and SQLite JSON |

### `backend/config.py`
| | |
|--|--|
| **Purpose** | Paths, viewports, thresholds, AI config |
| **Key symbols** | `THRESHOLDS`, `VIEWPORTS`, `AI_CONFIG`, `STATIC_CONFIG` |
| **Break if changed** | Env var names or defaults change detection behavior globally |

### `backend/database.py` — `ReportStore`
| | |
|--|--|
| **Purpose** | SQLite persistence (full report JSON per row) |
| **Methods** | `save()`, `get()`, `list_recent()`, `delete()` |
| **Called by** | `main.py`, `QAOrchestrator`, `ReportingAgent` |
| **Break if changed** | Schema or JSON shape breaks report retrieval |

### `backend/logging_config.py`
| | |
|--|--|
| **Purpose** | Shared `get_logger()` |
| **Break if changed** | Low risk; affects log output only |

---

## Backend — agents

### `agents/repo_agent.py` — `RepoAgent`
| | |
|--|--|
| **Purpose** | Clone repo, detect framework, discover structure |
| **In** | `repo_url` |
| **Out** | `RepoAnalysis` |
| **Calls** | `GitHubService`, `framework_detector` |
| **Called by** | `QAOrchestrator.run_github()` |

### `agents/exploration_agent.py` — `ExplorationAgent`
| | |
|--|--|
| **Purpose** | BFS crawl + page capture |
| **In** | seed URL, `report_id` |
| **Out** | `List[PageCapture]` |
| **Calls** | `create_explorer()`, `emit_scan_event`, `is_crawlable_url` |
| **Called by** | `run_url()`, GitHub deploy-URL branch |

### `agents/testing_agent.py` — `TestingAgent`
| | |
|--|--|
| **Purpose** | Rule-based QA on captures |
| **In** | `List[PageCapture]` |
| **Out** | `List[Finding]` |
| **Calls** | `accessibility_analyzer`, `visual_analyzer`, `console_filters`, `url_filters` |
| **Called by** | `run_url()`, GitHub deploy branch |

### `agents/static_analysis_agent.py` — `StaticAnalysisAgent`
| | |
|--|--|
| **Purpose** | GitHub-only source scan wrapper |
| **Calls** | `static_analyzer.analyze_repository()` |
| **Called by** | `run_github()` only |

### `agents/attribution_agent.py` — `AttributionAgent`
| | |
|--|--|
| **Purpose** | Thin wrapper over source attribution |
| **Calls** | `source_attribution.enrich_findings()` |
| **Called by** | `run_github()` only |

### `agents/reporting_agent.py` — `ReportingAgent`
| | |
|--|--|
| **Purpose** | Write artefacts + save to DB |
| **Calls** | `ReportGenerator.generate()`, `ReportStore.save()` |
| **Called by** | `_finalize()` |

---

## Backend — services

### `services/scan_service.py` — `ScanService`
| | |
|--|--|
| **Purpose** | Phase 2: create scan state, run orchestrator in thread |
| **Called by** | `POST /scan` in `main.py` |
| **Calls** | `scan_registry`, `QAOrchestrator.run_url/run_github` |

### `services/event_bus.py`
| | |
|--|--|
| **Purpose** | Live events + scan state for workspace |
| **Key symbols** | `scan_registry`, `emit_scan_event`, `ScanState`, `ScanProgress` |
| **Called by** | Agents, orchestrator, WebSocket handler |
| **Break if changed** | Event type names or payload shape breaks React timeline/findings |

### `services/playwright_service.py`
| | |
|--|--|
| **Purpose** | Browser capture (Playwright or HTTP fallback) |
| **Key symbols** | `PlaywrightExplorer`, `HttpExplorer`, `create_explorer()` |
| **Calls** | `accessibility_analyzer`, `visual_analyzer`, `interaction_tester`, `asset_validator`, `bbox_enricher` |
| **Break if changed** | `PageCapture` fields or screenshot paths break testing + preview |

### `services/accessibility_analyzer.py`
| | |
|--|--|
| **Purpose** | axe-core mapping or offline BeautifulSoup audit |
| **Key funcs** | `map_axe_results()`, `analyze_html()`, `get_axe_script()` |

### `services/visual_analyzer.py`
| | |
|--|--|
| **Purpose** | Layout metrics → findings (overflow, gaps, overlaps) |
| **Key func** | `analyze_layout_metrics()` |
| **Uses** | `finding_normalizer.is_false_positive_overlap()` |

### `services/static_analyzer.py`
| | |
|--|--|
| **Purpose** | Repo-wide static rules (JS/TS/Python AST) |
| **Key func** | `analyze_repository()` |

### `services/finding_normalizer.py`
| | |
|--|--|
| **Purpose** | Dedup, merge, suppress 404 noise |
| **Key func** | `normalize_findings()` → `{unique_findings, raw_observation_count, suppressed_count}` |
| **Break if changed** | Dedup keys change finding counts shown in UI and reports |

### `services/source_attribution.py`
| | |
|--|--|
| **Purpose** | Map findings → source file/line + fix text |
| **Key funcs** | `enrich_findings()`, `attribute_finding()`, `detect_deploy_url()`, `RepoSearcher` |
| **Break if changed** | GitHub mode loses file/line hints and fix recommendations |

### `services/source_snippets.py`
| | |
|--|--|
| **Purpose** | Cache repo files; serve `GET /source/{id}` |
| **Key funcs** | `build_source_cache()`, `read_source_file()` |

### `services/bbox_enricher.py`
| | |
|--|--|
| **Purpose** | Attach `bounding_box` to findings for screenshot highlights |
| **Key func** | `enrich_findings_with_bboxes()` |

### `services/ai_verifier.py`
| | |
|--|--|
| **Purpose** | Optional Ollama annotation |
| **Key func** | `verify_findings()` → `(findings, AIReviewResult)` |
| **Break if changed** | Must never change finding count; only adds `ai_*` fields |

### `services/report_generator.py` — `ReportGenerator`
| | |
|--|--|
| **Purpose** | Write `.json` and `.html` to `backend/reports/` |
| **Template** | `templates/report.html.j2` |

### `services/github_service.py` — `GitHubService`
| | |
|--|--|
| **Purpose** | Git clone + cleanup |
| **Methods** | `clone()`, `cleanup()`, `is_available()` |

### `services/framework_detector.py`
| | |
|--|--|
| **Purpose** | Detect React/Vue/Next/etc. from repo files |
| **Key func** | `detect_framework()` |

### `services/interaction_tester.py`
| | |
|--|--|
| **Purpose** | Click buttons; flag dead controls |
| **Key func** | `probe_non_functional_buttons()` |

### `services/asset_validator.py`
| | |
|--|--|
| **Purpose** | HEAD-check images/CSS/JS |
| **Key func** | `collect_broken_assets()` |

### `services/url_filters.py` / `services/console_filters.py`
| | |
|--|--|
| **Purpose** | Skip PDFs, downloads, noisy console lines |

---

## Backend — templates

### `backend/templates/report.html.j2`
| | |
|--|--|
| **Purpose** | V1 HTML report layout |
| **In** | `Report`, `findings`, `summary` from `ReportGenerator` |
| **Break if changed** | Field names must match `Report` / `Finding` |

---

## Frontend

### `frontend/src/main.tsx`
| | |
|--|--|
| **Purpose** | React entry, mounts `App` |

### `frontend/src/App.tsx`
| | |
|--|--|
| **Purpose** | Workspace layout and state |
| **Calls** | `startScan`, `useScanWebSocket`, `useScanPoller`, all panel components |
| **Break if changed** | Central wiring; event handlers drive live UI |

### `frontend/src/types.ts`
| | |
|--|--|
| **Purpose** | `Finding`, `ScanEvent`, `ScanState`, `ScanProgress` TS types |
| **Must match** | Backend `Finding.to_dict()` and `ScanState.to_dict()` |

### `frontend/src/hooks/useScanWebSocket.ts`
| | |
|--|--|
| **Purpose** | WS client, scan API helpers |
| **Exports** | `useScanWebSocket`, `useScanPoller`, `startScan`, `fetchSource` |
| **Calls** | `POST /scan`, `GET /scan/{id}`, `WS /ws/scan/{id}`, `GET /source/{id}` |

### `frontend/src/components/TopBar.tsx`
| | |
|--|--|
| **Purpose** | Mode toggle, target input, Run button, raw/unique/suppressed stats |

### `frontend/src/components/ProgressCards.tsx`
| | |
|--|--|
| **Purpose** | Shows 8 pipeline stages from `ScanProgress` |

### `frontend/src/components/FindingsPanel.tsx`
| | |
|--|--|
| **Purpose** | Filterable finding list, severity/type chips, AI verdict badges |

### `frontend/src/components/BrowserPreview.tsx`
| | |
|--|--|
| **Purpose** | Screenshot from `/screenshots/`, viewport toggle, bbox overlay |

### `frontend/src/components/Timeline.tsx`
| | |
|--|--|
| **Purpose** | Last 80 `ScanEvent` rows |

### `frontend/src/components/FixDetailsPanel.tsx`
| | |
|--|--|
| **Purpose** | Root cause, fixes, evidence, source code via `fetchSource()` |

### `frontend/src/styles/workspace.css`
| | |
|--|--|
| **Purpose** | Workspace layout and panel styling |

**Build:** `npm run build` → `backend/static/workspace/`. Without build, `GET /` may 404.
