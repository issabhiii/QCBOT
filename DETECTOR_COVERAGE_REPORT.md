# QCbot Detector Coverage Report (Stabilization Pass)

This report audits detector reachability and output wiring for deployment readiness.

## Coverage Matrix

| Detector Name | Category | Enabled? | Actually Executed? | Report Output? | Test Coverage? |
|---|---|---|---|---|---|
| `accessibility_analyzer.map_axe_results` | Accessibility / ARIA / contrast (via axe rules) | Conditional (`axe.min.js`) | Yes (Playwright primary viewport) | Yes (`findings`, `accessibility_summary`) | Yes (`test_accessibility_analyzer.py`) |
| `accessibility_analyzer.analyze_html` | Accessibility fallback: alt/labels/lang/title/duplicate id | Yes | Yes (when axe absent) | Yes | Yes |
| `visual_analyzer._horizontal_overflow` | Visual QA / overflow | Yes | Yes | Yes | Yes (`test_visual_analyzer.py`) |
| `visual_analyzer._overlaps` | Visual QA / layout overlap | Conditional (`enable_subjective_layout`) | Yes (if toggle on) | Yes | Yes (toggle tests) |
| `visual_analyzer._text_clipping` | Visual QA / clipped text | Yes | Yes | Yes | Yes |
| `visual_analyzer._vertical_gaps` | Visual QA / duplicate visual defects | Conditional (suggestion/objective mode) | Yes | Yes (`visual_suggestions` or findings) | Yes |
| `visual_analyzer._hidden_content` | Visual QA / hidden content | Yes | Yes | Yes | Added test |
| `asset_validator.collect_broken_assets` | Visual QA / broken images, 404 assets | Yes | Yes (Playwright capture) | Yes (`Broken image asset`) | Yes (`test_asset_validator.py`) |
| `content_checker.check_content` | Content QA (placeholder, lorem, empty, typo, duplicate copy heuristics) | Yes | Yes (`enterprise_qc`) | Yes (`content_findings`, `content_summary`) | Yes (`test_content_qa.py`) |
| `console_analyzer.analyze_console_messages` | Technical QA (console errors, JS exceptions, failed resources) | Yes | Yes (`enterprise_qc`) | Yes | Yes (`test_testing_agent.py`, `test_enterprise_qc.py`) |
| `TestingAgent._network` | Technical QA (failed request, slow request, HTTP errors) | Yes | Yes | Yes | Yes |
| `link_checker.check_broken_links` | Technical QA (broken links) | Yes | Yes (`enterprise_qc`) | Yes | Partial (covered indirectly) |
| `TestingAgent._interaction` + `interaction_tester.probe_non_functional_buttons` | Interaction QA (dead buttons) | Yes | Yes | Yes | Yes (`test_interaction_tester.py`) |
| `journey_runner.run_journey_tests` | Interaction QA (journey/navigation failures) | Conditional (`special_tests`) | Yes when configured | Yes (`journey_results`, findings) | Yes (`test_enterprise_qc.py`) |
| `lighthouse_runner.run_lighthouse_audits` | Performance (scores + opportunities) | Conditional (`enable_lighthouse`, `npx`) | Yes when available | Yes (`lighthouse_results`, diagnostics/findings) | Yes |
| `browser_matrix.run_browser_matrix` | Performance/compat diagnostics | Yes (currently Chromium-only config) | Yes | Yes (`browser_matrix`) | Partial |
| `browser_matrix.run_device_matrix` | Visual responsive diagnostics | Yes | Yes | Yes (`device_matrix`, findings) | Yes |
| `deployment_discovery.discover_deployment` | Deployment/SEO preflight URL discovery | Yes | Yes in GitHub mode | Yes (`deployment_discovery`) | Yes (`test_deployment_discovery.py`) |
| `RepoAgent.analyze_local` | Repository analysis (framework/routes/forms/components) | GitHub mode | Yes | Yes (`repo_analysis`) | Yes (`test_repo_agent.py`) |
| `static_analyzer.analyze_repository` | Repository analysis (static code/dependency/config quality) | GitHub mode | Yes | Yes (`static_code` findings) | Yes (`test_static_analyzer.py`) |

## Missing / Partial / Unreachable Findings

- **Missing detector:** Accessibility heading hierarchy check is not implemented as a dedicated detector.
- **Missing detector:** Keyboard accessibility check is not implemented.
- **Missing detector:** ARIA semantic misuse is only covered when axe is available; offline fallback is partial.
- **Missing detector:** Broken forms (validation/submission failure) and modal failure checks are not implemented as dedicated runtime detectors.
- **Missing detector:** Render-blocking resource detector is not explicitly implemented (only Lighthouse opportunities).
- **Missing detector:** Deployment/SEO checks for favicon, robots.txt, sitemap, social/meta tags are not explicitly implemented as dedicated detectors.
- **Partial implementation:** Contrast issues require axe/Lighthouse; no deterministic fallback rule.
- **Partial implementation:** Z-index issues are not explicitly detected; overlap is used as a proxy when subjective mode is enabled.
- **Partial implementation:** Duplicate content detection exists heuristically in content QA, but no strict semantic duplicate detector.
- **Potentially unreachable objective output:** `visual_suggestion` findings are intentionally not objective defects in high-trust mode.
- **Disabled-by-config behavior:** overlap/vertical-gap objective findings depend on `QA_ENABLE_SUBJECTIVE_LAYOUT=true`.

## Stabilization Decisions Applied In This Pass

- Added **spatial suppression during detection** for:
  - broken images
  - overflow
  - layout overlap
  - clipped text
  - hidden content
  - duplicate visual defects
- Added configuration:
  - `QA_SPATIAL_SUPPRESSION_RADIUS_PX` (default `500`)
  - `QA_MAX_FINDINGS_PER_TYPE_PER_PAGE` (default `8`)
  - `QA_IMAGE_LOAD_GRACE_MS` (default `3000`)
- Added image readiness stabilization before broken-image audit:
  - load + network-idle wait
  - `img.complete && naturalWidth > 0`
  - decode/load/error wait with timeout fallback
  - lazy-load selectors included (`img[data-src]`, `img[data-lazy-src]`)
