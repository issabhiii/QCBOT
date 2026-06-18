"""FastAPI application exposing the QA Agent platform.

Endpoints
---------
* ``POST /test-url``        - test a live website by URL.
* ``POST /test-github``     - clone & statically analyse a GitHub repository.
* ``POST /scan``            - start Phase 2 live interactive scan.
* ``GET  /scan/{id}``       - poll live scan state.
* ``WS   /ws/scan/{id}``    - WebSocket event stream.
* ``GET  /report/{id}``     - retrieve the machine-readable JSON report.
* ``GET  /report/{id}/html``- retrieve the rendered HTML report.
* ``GET  /reports``         - list recent runs.
* ``GET  /health``          - liveness probe with back-end capability report.

Runs execute synchronously inside FastAPI's threadpool (endpoints are plain
``def``), which is required because the Playwright sync API cannot run inside an
asyncio event loop. Pass ``?background=true`` to fire-and-forget a run and poll
the report endpoint instead.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .config import AI_CONFIG, BACKEND_DIR, EVIDENCE_DIR, REPORTS_DIR, SCREENSHOTS_DIR, ensure_directories
from .database import ReportStore
from .logging_config import get_logger
from .models import (
    RunMode,
    ScanRequest,
    ScanStartResponse,
    TestGithubRequest,
    TestRunResponse,
    TestUrlRequest,
)
from .orchestrator import QAOrchestrator
from .services.ai_verifier import check_ollama_health
from .services.event_bus import scan_registry
from .services.github_service import GitHubService
from .services.github_webhook import (
    build_pr_scan_payload,
    fetch_github_diff_async,
    format_pr_review_comment,
)
from .services.playwright_service import PlaywrightExplorer
from .services.scan_service import ScanService
from .services.source_snippets import read_source_file

logger = get_logger(__name__)

store = ReportStore()
orchestrator = QAOrchestrator(store=store)
scan_service = ScanService(orchestrator)


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_directories()
    logger.info(
        "QA Agent %s starting (browser=%s, git=%s, ai=%s)",
        __version__,
        PlaywrightExplorer.is_available(),
        GitHubService.is_available(),
        AI_CONFIG.enabled,
    )
    yield
    logger.info("QA Agent shutting down")


app = FastAPI(
    title="QA Agent",
    version=__version__,
    description="Autonomous, offline website & repository testing platform.",
    lifespan=lifespan,
)

ensure_directories()
STATIC_DIR = BACKEND_DIR / "static"
WORKSPACE_DIR = STATIC_DIR / "workspace"
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/screenshots", StaticFiles(directory=str(SCREENSHOTS_DIR)), name="screenshots")
app.mount("/reports", StaticFiles(directory=str(REPORTS_DIR)), name="reports")
app.mount("/evidence", StaticFiles(directory=str(EVIDENCE_DIR)), name="evidence")
if WORKSPACE_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=str(WORKSPACE_DIR / "assets")), name="workspace_assets")


def _workspace_index() -> Path:
    built = WORKSPACE_DIR / "index.html"
    if built.is_file():
        return built
    return STATIC_DIR / "index.html"


def _response_for(report_dict: dict) -> TestRunResponse:
    rid = report_dict["report_id"]
    return TestRunResponse(
        report_id=rid,
        status=report_dict["status"],
        mode=report_dict["mode"],
        target=report_dict["target"],
        summary=report_dict.get("summary"),
        html_url=f"/report/{rid}/html",
        json_url=f"/report/{rid}",
    )


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "version": __version__,
        "playwright_available": PlaywrightExplorer.is_available(),
        "git_available": GitHubService.is_available(),
        "ai_enabled": AI_CONFIG.enabled,
        "ai_provider": AI_CONFIG.provider if AI_CONFIG.enabled else None,
    }


@app.get("/health/ai")
def health_ai() -> dict:
    """AI provider health probe (Ollama connectivity and model availability)."""
    health_result = check_ollama_health(AI_CONFIG)
    return {
        "enabled": AI_CONFIG.enabled,
        "provider": AI_CONFIG.provider,
        "model": AI_CONFIG.model,
        "ollama_url": AI_CONFIG.ollama_url,
        "timeout_seconds": AI_CONFIG.timeout_seconds,
        "health": health_result,
    }


@app.get("/")
def root() -> FileResponse:
    """Serve the Phase 2 QA Workspace UI."""
    index = _workspace_index()
    if not index.is_file():
        raise HTTPException(status_code=404, detail="Frontend not found")
    return FileResponse(str(index), media_type="text/html")


@app.get("/workspace")
def workspace_spa() -> FileResponse:
    """SPA route for workspace."""
    index = _workspace_index()
    if not index.is_file():
        raise HTTPException(status_code=404, detail="Frontend not found")
    return FileResponse(str(index), media_type="text/html")


@app.get("/workspace/{report_id}")
def workspace_report(report_id: str) -> FileResponse:
    """Open workspace focused on a completed report."""
    if store.get(report_id) is None and scan_registry.get_state(report_id) is None:
        raise HTTPException(status_code=404, detail="Report not found")
    index = _workspace_index()
    return FileResponse(str(index), media_type="text/html")


@app.get("/api")
def api_info() -> dict:
    return {
        "name": "QA Agent",
        "version": __version__,
        "docs": "/docs",
        "ui": "/",
        "endpoints": [
            "/test-url",
            "/test-github",
            "/scan",
            "/scan/{id}",
            "/ws/scan/{id}",
            "/report/{id}",
            "/reports",
            "/source/{report_id}",
            "/health",
            "/health/ai",
            "/api/webhook/github",
        ],
    }


# ------------------------------------------------------------------ #
# Phase 2 — Live scan API
# ------------------------------------------------------------------ #
@app.post("/scan", response_model=ScanStartResponse)
def start_scan(request: ScanRequest, background_tasks: BackgroundTasks) -> ScanStartResponse:
    if request.mode == "url" and not request.target.startswith(("http://", "https://")):
        raise HTTPException(status_code=422, detail="URL target must start with http:// or https://")
    scan_id, report_id = scan_service.start_scan(
        request.mode,
        request.target,
        request.special_tests,
        custom_instructions=request.custom_instructions,
        viewport_mode=request.viewport_mode,
        headed=request.headed,
    )
    background_tasks.add_task(
        scan_service.run_scan_async,
        scan_id,
        request.mode,
        request.target,
        request.special_tests,
        custom_instructions=request.custom_instructions,
        viewport_mode=request.viewport_mode,
        headed=request.headed,
    )
    return ScanStartResponse(
        scan_id=scan_id,
        report_id=report_id,
        status="started",
        events_url=f"/ws/scan/{scan_id}",
        scan_url=f"/scan/{scan_id}",
        workspace_url=f"/workspace/{scan_id}",
    )


@app.post("/api/webhook/github")
async def github_webhook(request: Request, background_tasks: BackgroundTasks) -> JSONResponse:
    """GitHub PR webhook — maps diff + intent to a live QC scan."""
    event_name = request.headers.get("x-github-event", "")
    payload = await request.json()
    if event_name not in {"pull_request", "pull_request_target"}:
        return JSONResponse({"accepted": True, "ignored": True, "reason": f"unsupported event {event_name}"})

    action = (payload.get("action") or "").lower()
    if action not in {"opened", "synchronize", "reopened", "ready_for_review"}:
        return JSONResponse({"accepted": True, "ignored": True, "reason": f"unsupported action {action}"})

    pull_request = payload.get("pull_request") or {}
    diff_url = pull_request.get("diff_url")
    if not diff_url:
        raise HTTPException(status_code=400, detail="pull_request.diff_url missing from payload")

    try:
        diff_text = await fetch_github_diff_async(diff_url)
        pr_payload = build_pr_scan_payload(pull_request=pull_request, diff_text=diff_text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("GitHub webhook preprocessing failed")
        raise HTTPException(status_code=502, detail=f"Failed to fetch or parse PR diff: {exc}") from exc

    target_url = pr_payload["target_url"]
    scan_id, report_id = scan_service.start_scan(
        "url",
        target_url,
        special_tests=[],
        custom_instructions=pr_payload["custom_instructions"],
        viewport_mode=pr_payload["viewport_mode"],
        headed=False,
        pr_metadata={
            "pr_number": pr_payload.get("pr_number"),
            "pr_title": pr_payload.get("pr_title"),
            "changed_files": pr_payload.get("changed_files", []),
            "matched_locators": pr_payload.get("matched_locators", []),
            "comment_url": pull_request.get("comments_url"),
            "issue_url": pull_request.get("issue_url"),
        },
    )

    background_tasks.add_task(
        scan_service.run_scan_async,
        scan_id,
        "url",
        target_url,
        [],
        custom_instructions=pr_payload["custom_instructions"],
        viewport_mode=pr_payload["viewport_mode"],
        headed=False,
    )

    return JSONResponse(
        {
            "accepted": True,
            "scan_id": scan_id,
            "report_id": report_id,
            "target_url": target_url,
            "changed_files": pr_payload.get("changed_files", []),
            "matched_locators": pr_payload.get("matched_locators", []),
            "events_url": f"/ws/scan/{scan_id}",
            "workspace_url": f"/workspace/{scan_id}",
        }
    )


@app.get("/scan/{scan_id}")
def get_scan(scan_id: str, include_events: bool = True) -> JSONResponse:
    state = scan_registry.get_state(scan_id)
    bus = scan_registry.get_bus(scan_id)
    if state is None:
        report = store.get(scan_id)
        if report is None:
            raise HTTPException(status_code=404, detail="Scan not found")
        return JSONResponse(
            content={
                "scan_id": scan_id,
                "report_id": scan_id,
                "status": report.get("status", "completed"),
                "findings": report.get("findings", []),
                "events": report.get("events", []) if include_events else [],
                "progress": report.get("progress", {}),
                "raw_observation_count": report.get("raw_observation_count", 0),
                "suppressed_duplicate_count": report.get("suppressed_duplicate_count", 0),
                "normalized_finding_count": report.get("normalized_finding_count", 0),
                "ai_review": report.get("ai_review", {}),
                "deployment_discovery": report.get("deployment_discovery", {}),
            }
        )
    events = bus.get_events() if bus and include_events else []
    return JSONResponse(content=state.to_dict(events=events))


@app.websocket("/ws/scan/{scan_id}")
async def ws_scan(websocket: WebSocket, scan_id: str) -> None:
    await websocket.accept()
    bus = scan_registry.get_bus(scan_id)
    if bus is None:
        report = store.get(scan_id)
        if report:
            for event in report.get("events", []):
                await websocket.send_json(event)
            await websocket.close()
            return
        await websocket.close(code=1008, reason="Scan not found")
        return

    sent = 0
    try:
        while True:
            events = bus.get_events(since_index=sent)
            for event in events:
                await websocket.send_json(event)
                sent += 1

            state = scan_registry.get_state(scan_id)
            if state and state.status in ("completed", "failed"):
                await asyncio.sleep(0.4)
                for event in bus.get_events(since_index=sent):
                    await websocket.send_json(event)
                    sent += 1
                break
            await asyncio.sleep(0.25)
    except WebSocketDisconnect:
        pass
    except Exception as exc:  # noqa: BLE001
        logger.debug("WebSocket closed for %s: %s", scan_id, exc)


@app.get("/source/{report_id}")
def get_source(report_id: str, file: str = Query(..., description="Relative source file path")) -> JSONResponse:
    report = store.get(report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found")
    if report.get("mode") != "github":
        raise HTTPException(status_code=400, detail="Source viewer is only available for GitHub mode reports")

    source_cache = report.get("source_cache", {})
    repo_path = None
    repo_analysis = report.get("repo_analysis") or {}
    if repo_analysis.get("local_path"):
        repo_path = repo_analysis["local_path"]

    content = read_source_file(repo_path, source_cache, file)
    if content is None:
        raise HTTPException(status_code=404, detail="Source file not found or not cached")

    return JSONResponse(content={"file": file.replace("\\", "/"), "content": content})


# ------------------------------------------------------------------ #
# V1 endpoints (unchanged contract)
# ------------------------------------------------------------------ #
@app.post("/test-url", response_model=TestRunResponse)
def test_url(
    request: TestUrlRequest,
    background_tasks: BackgroundTasks,
    background: bool = Query(False, description="Run asynchronously and poll the report."),
) -> TestRunResponse:
    report = orchestrator.create_pending(RunMode.URL, request.url)
    if background:
        background_tasks.add_task(orchestrator.run_url, request.url, report)
        return _response_for(report.to_dict())
    completed = orchestrator.run_url(request.url, report)
    return _response_for(completed.to_dict())


@app.post("/test-github", response_model=TestRunResponse)
def test_github(
    request: TestGithubRequest,
    background_tasks: BackgroundTasks,
    background: bool = Query(False, description="Run asynchronously and poll the report."),
) -> TestRunResponse:
    report = orchestrator.create_pending(RunMode.GITHUB, request.repo_url)
    if background:
        background_tasks.add_task(orchestrator.run_github, request.repo_url, report)
        return _response_for(report.to_dict())
    completed = orchestrator.run_github(request.repo_url, report)
    return _response_for(completed.to_dict())


@app.get("/report/{report_id}")
def get_report(report_id: str) -> JSONResponse:
    report = store.get(report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found")
    return JSONResponse(content=report)


@app.get("/report/{report_id}/html")
def get_report_html(report_id: str) -> FileResponse:
    report = store.get(report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found")
    html_path = Path(REPORTS_DIR) / f"{report_id}.html"
    if not html_path.is_file():
        raise HTTPException(status_code=404, detail="HTML report not generated")
    return FileResponse(str(html_path), media_type="text/html")


@app.get("/reports")
def list_reports(limit: int = Query(50, ge=1, le=500)) -> dict:
    return {"reports": store.list_recent(limit=limit)}


@app.delete("/report/{report_id}")
def delete_report(report_id: str) -> dict:
    if not store.delete(report_id):
        raise HTTPException(status_code=404, detail="Report not found")
    return {"deleted": report_id}
