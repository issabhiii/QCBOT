# Data Flow

Step-by-step paths through the codebase. Arrows show call/data direction.

---

## 1. URL scan flow

```
Client
  │  POST /test-url  {url}
  │  POST /scan      {mode:"url", target}
  ▼
main.py
  │  orchestrator.create_pending(URL)  OR  scan_service.start_scan()
  ▼
QAOrchestrator.run_url()
  │
  ├─► ExplorationAgent.explore(url, report_id)
  │     │
  │     ├─► create_explorer() → PlaywrightExplorer | HttpExplorer
  │     │     └─► capture_page() per URL
  │     │           → PageCapture (links, network, console, viewports, html)
  │     │           → emit: page_scanning, screenshot_taken, viewport_changed
  │     └─► BFS queue (max_pages, max_depth)
  │
  ├─► TestingAgent.run(pages)
  │     └─► List[Finding]  (functional, network, a11y, layout, console, …)
  │
  ├─► source_attribution.enrich_findings(findings, "")   ← no repo path
  │
  └─► _finalize(report)
        ├─► finding_normalizer.normalize_findings()
        ├─► bbox_enricher.enrich_findings_with_bboxes()
        ├─► ai_verifier.verify_findings()        [if QA_AI_ENABLED]
        └─► ReportingAgent.finalize()
              └─► ReportStore.save() + reports/*.json/html
```

**Phase 2 difference:** `ScanService` runs the same `run_url()` in a background thread with `EventBus` active; client watches via WebSocket.

---

## 2. GitHub scan flow

```
Client
  │  POST /test-github  {repo_url}
  │  POST /scan         {mode:"github", target: repo URL}
  ▼
QAOrchestrator.run_github()
  │
  ├─► RepoAgent.analyze(repo_url)
  │     ├─► GitHubService.clone() → temp_repos/
  │     ├─► framework_detector.detect_framework()
  │     └─► RepoAnalysis (pages, routes, components, …)
  │     emit: code_analysis
  │
  ├─► StaticAnalysisAgent.run(local_path)
  │     └─► static_analyzer.analyze_repository() → static_code findings
  │
  ├─► detect_deploy_url(local_path)   ← package.json "homepage"
  │     │
  │     └─ if URL found ─► ExplorationAgent + TestingAgent (same as URL flow)
  │                         findings.extend(browser_findings)
  │
  ├─► AttributionAgent.enrich(findings, local_path, analysis)
  │     └─► source_attribution.enrich_findings()
  │           → likely_file, likely_line, root_cause, suggested_fix, …
  │
  ├─► build_source_cache(findings, local_path) → report.source_cache
  │
  ├─► GitHubService.cleanup(local_path)   [finally block]
  │
  └─► _finalize(report)   ← same as URL flow
```

---

## 3. Live workspace flow

```
Browser  GET /
  ▼
App.tsx  user clicks "Run QA Test"
  │
  ├─► POST /scan  →  { scan_id, events_url: "/ws/scan/{id}" }
  │
  ├─► useScanWebSocket(scan_id)
  │     WS /ws/scan/{id}  ← polls EventBus every 250ms
  │     on message → update events[], findings[], screenshot state
  │
  └─► useScanPoller(scan_id)
        GET /scan/{id} every 1.5s → full ScanState backup

Background thread (ScanService._run_scan):
  set_active_bus(bus)
    → QAOrchestrator.run_url | run_github
    → agents call emit_scan_event() / update_scan_state()
  reset_active_bus()

User selects finding:
  FindingsPanel → FixDetailsPanel
  BrowserPreview shows screenshot + bounding_box overlay
  FixDetailsPanel → GET /source/{report_id}?file=...  [GitHub mode]
```

---

## 4. Finding normalization flow

```
Raw findings (many duplicates across pages/viewports)
  ▼
normalize_findings(raw_findings, pages)
  │
  ├─► Suppress 404 secondary noise (missing title on 404 page, etc.)
  ├─► Suppress descendant overflow duplicates
  ├─► Group by _dedup_key()  (type + title + selector + url + …)
  ├─► _merge_group() → one primary finding
  │     affected_pages[], affected_viewports[], occurrences, suppressed_duplicates
  └─► Sort by severity
  ▼
report.raw_observation_count
report.suppressed_duplicate_count
report.normalized_finding_count
report.findings = unique_findings
```

**Live path:** Raw findings also emitted as `issue_found` events during scan; final counts updated in `_finalize()`.

---

## 5. Source attribution flow

```
Finding (from browser or static scan)
  ▼
extract_dom_context(finding)  → DomContext (selector, classes, text, route, …)
  ▼
RepoSearcher.search(repo_path, ctx, repo_analysis)
  │  Match signals: className, id, text snippet, route file, Tailwind (mt-96, …)
  ▼
AttributionResult (file, line, component, confidence, matched_on)
  ▼
recommend_fix(finding, ctx, attribution)
  │  Sets: root_cause, suggested_fix, before_after_example
  ▼
Finding enriched (likely_file, likely_line, …)
  ▼
build_source_cache()  → stored in report for GET /source after repo deleted
```

**URL mode:** `enrich_findings(findings, "")` — attribution skipped (no repo).

**Static findings:** Already have `file`/`line`; attribution may still add fix text.

---

## 6. AI verification flow

```
_finalize() after normalize_findings()
  ▼
verify_findings(findings, pages)
  │
  ├─ if QA_AI_ENABLED=false → skip, status="skipped"
  │
  ├─ if Ollama unreachable → skip, status="unavailable"
  │
  └─ for each finding (max QA_AI_MAX_FINDINGS):
        build_llm_input(finding)     ← redacted evidence JSON
        _call_ollama()               ← POST /api/generate
        validate_llm_response()      ← strict JSON check
        _apply_annotation()          ← ai_verdict, ai_confidence, ai_reason, improved_fix
        emit: ai_finding_review_started/completed
  ▼
report.ai_review = AIReviewResult.to_dict()
Finding count unchanged
```

---

## 7. Report generation flow

```
_finalize()
  ▼
ReportingAgent.finalize(report)
  │
  ├─► ReportGenerator.generate_json(report)
  │     report.to_dict() → backend/reports/{id}.json
  │
  ├─► ReportGenerator.generate_html(report)
  │     Jinja2 report.html.j2 → backend/reports/{id}.html
  │
  └─► ReportStore.save(report.to_dict())
        SQLite qa_agent.db

emit: report_generated, scan_completed

Client retrieval:
  GET /report/{id}        → full JSON
  GET /report/{id}/html   → FileResponse
  GET /reports            → list_recent metadata
```

**Summary fields** built in `Report.summary()`: severity/type breakdown, raw vs unique counts, optional `ai_review`.
