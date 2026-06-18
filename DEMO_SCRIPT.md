# 5-Minute Demo Script — Ooredoo

Use with QA Agent running: `uvicorn backend.main:app --reload --port 8000`  
Demo site: `testwebsites/qa-demo-site/bad-site` on port 5173.

---

## 0:00 — Problem (45 sec)

> Manual QA is slow and inconsistent. Teams miss accessibility gaps, mobile layout bugs, and console errors until production.
>
> Cloud AI tools send code and URLs to third parties — a problem for telecom workloads with compliance and data-residency requirements.

---

## 0:45 — Solution (30 sec)

> **QA Agent** is an offline-first platform. Give it a **URL** or **GitHub repo**; it crawls the site, runs deterministic checks, and produces a developer-ready report — JSON and HTML — with no paid API keys.
>
> Phase 2 adds a **live workspace**: findings, screenshots, and a timeline as the scan runs.

---

## 1:15 — Architecture (60 sec)

> Three layers:
>
> 1. **FastAPI** (`main.py`) — REST + WebSocket
> 2. **Pipeline** (`QAOrchestrator`) — six agents: repo, exploration, testing, static analysis, attribution, reporting
> 3. **React workspace** — built into `backend/static/workspace/`
>
> **URL mode:** crawl → test rules → normalize → report.  
> **GitHub mode:** clone → static scan → optional live test of deploy URL → map findings to source files.
>
> Everything runs on your machine. Optional **Ollama** adds AI *labels* only — it never creates or deletes findings.

*Optional whiteboard:*

```
URL  → ExplorationAgent → TestingAgent → normalize → report
GitHub → RepoAgent → StaticAnalysis → [live QA] → Attribution → report
```

---

## 2:15 — Live demo (90 sec)

**Setup (before meeting):** Start `bad-site` dev server; open `http://localhost:8000`.

1. **Start scan**  
   > Mode: URL. Target: `http://127.0.0.1:5173/`  
   > Click **Run QA Test**.

2. **Progress cards**  
   > Watch exploration, accessibility, layout, responsive turn green — all deterministic engines.

3. **Timeline**  
   > `page_scanning`, `screenshot_taken`, `issue_found` events stream in real time.

4. **Findings panel**  
   > Click a HIGH item — e.g. missing alt, vertical gap, mobile overflow.  
   > Reference: `testwebsites/qa-demo-site/EXPECTED_FINDINGS.md` lists 15 seeded issues.

5. **Browser preview**  
   > Screenshot with yellow highlight on the affected element (`bounding_box` from `bbox_enricher`).

6. **Fix details**  
   > Root cause and suggested fix. For GitHub mode you'd also see file/line and source viewer.

7. **Report**  
   > Open `/report/{scan_id}/html` — same findings in a shareable HTML report.

---

## 3:45 — Why offline matters (30 sec)

> Ooredoo handles sensitive customer-facing systems. QA Agent:
>
> - Runs Playwright, static analysis, and rules **locally**
> - Stores reports in **SQLite** on your server
> - Clones repos to **temp_repos/** and deletes after scan
> - Never requires OpenAI/Claude unless you opt into **local Ollama**
>
> Air-gapped and on-prem friendly.

---

## 4:15 — Where AI fits (30 sec)

> The **deterministic engine finds issues**. AI is optional (`QA_AI_ENABLED=true` + Ollama):
>
> - Verdict badges: real / likely false positive / uncertain
> - Optional improved fix text
> - Capped at 25 findings per scan, secrets redacted
>
> If Ollama is down, the scan still completes — AI is skipped safely.

---

## 4:45 — Future roadmap (15 sec)

> - CI/CD plugin (`POST /test-url?background=true`)
> - Custom rule packs per product line
> - Deeper framework-specific tests (React Router, i18n)
> - Team dashboards from `GET /reports`
> - Optional on-prem Ollama cluster for larger review batches

---

## Quick backup commands

```bash
# API-only demo (no UI)
curl -X POST http://localhost:8000/test-url -H "Content-Type: application/json" -d "{\"url\":\"http://127.0.0.1:5173/\"}"

# GitHub mode
curl -X POST http://localhost:8000/test-github -H "Content-Type: application/json" -d "{\"repo_url\":\"https://github.com/org/repo\"}"
```

**Talking point:** Scan `bad-site`, then `fixed-site` — show finding count drop proves the tool catches real regressions.
