"""Deterministic natural-language and instruction-driven journey test runner."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ..logging_config import get_logger
from ..models import Finding, FindingType, Severity
from .failure_recording import build_failure_recording
from .journey_engine import (
    JourneySessionResult,
    build_pr_test_instructions,
    looks_like_instruction_dsl,
    run_instruction_session,
)
from .spa_navigation import discover_navigation_targets

logger = get_logger(__name__)


@dataclass
class JourneyStep:
    action: str
    target: Optional[str] = None
    description: str = ""


@dataclass
class JourneyPlan:
    raw_text: str
    steps: List[JourneyStep] = field(default_factory=list)
    verify_works: bool = False
    verify_visible: Optional[str] = None


def parse_journey_text(text: str) -> JourneyPlan:
    """Parse plain-English journey into deterministic steps (legacy NL mode)."""
    text = text.strip()
    plan = JourneyPlan(raw_text=text)

    if re.search(r"from the home page", text, re.I):
        plan.steps.append(JourneyStep("start_home", description="Start at home page"))

    find_page = re.search(r"find the (.+?) page", text, re.I)
    if find_page:
        plan.steps.append(
            JourneyStep("find_page", target=find_page.group(1).strip(), description=f"Find {find_page.group(1)} page")
        )

    goto = re.search(r"(?:open|click|go to)\s+(?:the\s+)?(.+?)(?:\s+and|\s*$)", text, re.I)
    if goto and not find_page:
        plan.steps.append(JourneyStep("goto", target=goto.group(1).strip(), description=f"Navigate to {goto.group(1)}"))

    if re.search(r"check if it works|verify (?:it |page )?works|verify page loads", text, re.I):
        plan.verify_works = True

    visible = re.search(r"verify (.+?) (?:is|are) visible|check (?:the )?(.+?) is visible", text, re.I)
    if visible:
        plan.verify_visible = (visible.group(1) or visible.group(2) or "").strip()

    if re.search(r"check (?:the )?form is visible", text, re.I):
        plan.verify_visible = "form"

    if re.search(r"sideways scroll|horizontal scroll|carousel", text, re.I):
        plan.steps.append(JourneyStep("swipe_hint", description="Horizontal scroll area"))

    if re.search(r"learn more", text, re.I):
        plan.steps.append(JourneyStep("click_learn_more", target="Learn More", description="Click Learn More"))

    return plan


def run_journey_tests(
    seed_url: str,
    tests: List[str],
    browser=None,
    report_id: Optional[str] = None,
    *,
    custom_instructions: str = "",
    viewport_mode: str = "desktop",
    headed: Optional[bool] = None,
) -> tuple[List[Dict[str, Any]], List[Finding]]:
    """Execute journey tests; returns journey results and failure findings."""
    _ = browser  # legacy param — journey engine launches its own browser session

    instruction_blocks = _collect_instruction_blocks(tests, custom_instructions)
    if not instruction_blocks:
        return [], []

    session_id = report_id or "journey"
    results: List[Dict[str, Any]] = []
    findings: List[Finding] = []

    for block in instruction_blocks:
        if looks_like_instruction_dsl(block):
            session = run_instruction_session(
                session_id=session_id,
                seed_url=seed_url,
                instructions_text=block,
                viewport_mode=viewport_mode,
                headed=headed,
            )
            result = _session_to_result_dict(block, session)
        else:
            result = _run_legacy_nl_journey(seed_url, block, session_id, viewport_mode, headed)
        results.append(result)
        if result["status"] == "failed":
            findings.append(_journey_failure_finding(result, seed_url))

    return results, findings


def _collect_instruction_blocks(tests: List[str], custom_instructions: str) -> List[str]:
    blocks: List[str] = []
    if custom_instructions.strip():
        blocks.append(custom_instructions.strip())
    for raw in tests:
        raw = raw.strip()
        if not raw:
            continue
        if "\n" in raw:
            blocks.append(raw)
        else:
            blocks.append(raw)
    return blocks


def _session_to_result_dict(test_label: str, session: JourneySessionResult) -> Dict[str, Any]:
    return {
        "test": test_label,
        "status": "passed" if session.status == "passed" else "failed",
        "steps_executed": [s.action for s in session.steps],
        "step_details": [
            {
                "step_number": s.step_number,
                "action": s.action,
                "assertion_passed": s.assertion_passed,
                "screenshot_path": s.screenshot_path,
                "bounding_box_delta": s.bounding_box_delta,
                "error": s.error,
            }
            for s in session.steps
        ],
        "deterministic_faults": session.deterministic_faults,
        "video_path": session.video_path,
        "trace_path": session.trace_path,
        "final_url": session.final_url,
        "failure_reason": session.failure_reason,
        "failure_recording": build_failure_recording(
            page_url=session.final_url or "",
            steps=[s.action for s in session.steps],
        ),
    }


def _run_legacy_nl_journey(
    seed_url: str,
    text: str,
    session_id: str,
    viewport_mode: str,
    headed: Optional[bool],
) -> Dict[str, Any]:
    plan = parse_journey_text(text)
    dsl_lines = [f"goto {seed_url}", "checkpoint"]

    for step in plan.steps:
        if step.action == "swipe_hint":
            dsl_lines.append("swipe selector=[class*='carousel'], [class*='slider'], [class*='scroll'] direction=left ms=300")
        elif step.action == "click_learn_more" and step.target:
            dsl_lines.append(f'click text={step.target}')
            dsl_lines.append("checkpoint")
        elif step.action in ("find_page", "goto") and step.target:
            dsl_lines.append(f"click text={step.target}")
            dsl_lines.append("checkpoint")

    if plan.verify_visible:
        if plan.verify_visible == "form":
            dsl_lines.append("assert_visible selector=form")
        else:
            dsl_lines.append(f"assert_visible text={plan.verify_visible}")

    session = run_instruction_session(
        session_id=session_id,
        seed_url=seed_url,
        instructions_text="\n".join(dsl_lines),
        viewport_mode=viewport_mode,
        headed=headed,
    )
    result = _session_to_result_dict(text, session)
    if plan.verify_works and session.status == "passed" and session.final_url:
        if "404" in (session.final_url or "").lower():
            result["status"] = "failed"
            result["failure_reason"] = "Navigation resulted in 404 page"
    return result


def _journey_failure_finding(result: Dict[str, Any], seed_url: str) -> Finding:
    return Finding(
        type=FindingType.JOURNEY,
        severity=Severity.HIGH,
        title="Journey step failed",
        description=result.get("failure_reason", "Journey test failed"),
        recommendation="Review journey instructions and verify targets exist on the page.",
        page_url=result.get("final_url", seed_url),
        evidence=result,
        qc_priority="P1",
        failure_recording=result.get("failure_recording", {}),
    )


def _execute_plan(
    seed_url: str, plan: JourneyPlan, browser, report_id: Optional[str] = None
) -> Dict[str, Any]:
    """Legacy executor kept for unit tests that import it directly."""
    from ..config import USER_AGENT

    context = browser.new_context(user_agent=USER_AGENT)
    page = context.new_page()
    executed_steps: List[str] = []
    try:
        page.goto(seed_url, wait_until="load", timeout=30000)
        page.wait_for_timeout(1000)
        for step in plan.steps:
            if step.action == "start_home":
                executed_steps.append("Opened seed URL as home")
                continue
            if step.action in ("find_page", "goto") and step.target:
                targets = discover_navigation_targets(page)
                match = _fuzzy_match_target(targets, step.target.lower())
                if not match:
                    return {
                        "test": plan.raw_text,
                        "status": "failed",
                        "failure_reason": f"No navigation target found for '{step.target}'",
                        "steps_executed": executed_steps,
                        "final_url": page.url,
                    }
                page.locator(match["selector"]).first.click(timeout=5000)
                page.wait_for_timeout(1500)
                executed_steps.append(f"Clicked '{match.get('text') or match['selector']}'")
        return {
            "test": plan.raw_text,
            "status": "passed",
            "steps_executed": executed_steps,
            "final_url": page.url,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "test": plan.raw_text,
            "status": "failed",
            "failure_reason": str(exc),
            "steps_executed": executed_steps,
            "final_url": page.url if page else seed_url,
        }
    finally:
        context.close()


def _fuzzy_match_target(targets: List[Dict], query: str) -> Optional[Dict]:
    for t in targets:
        text = (t.get("text") or "").lower()
        href = (t.get("href") or "").lower()
        if query in text or query in href:
            return t
    for t in targets:
        text = (t.get("text") or "").lower()
        if any(word in text for word in query.split() if len(word) > 3):
            return t
    return None
