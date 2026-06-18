"""Instruction-driven journey execution with geometry validation, video, and traces."""

from __future__ import annotations

import json
import re
import shlex
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple

from playwright.sync_api import Page, expect

from ..config import BACKEND_DIR, BROWSER_CONFIG, EVIDENCE_DIR, USER_AGENT
from ..logging_config import get_logger
from .event_bus import emit_scan_event
from .journey_deterministic import JourneyDeterministicPipeline, JourneyDeterministicState

logger = get_logger(__name__)

InstructionAction = Literal[
    "goto",
    "click",
    "fill",
    "press",
    "wait",
    "assert_text",
    "assert_visible",
    "assert_url",
    "scroll",
    "swipe",
    "focus",
    "checkpoint",
]

DEFAULT_WAIT_MS = 750


class StateValidationFailure(RuntimeError):
    pass


@dataclass(slots=True)
class ParsedInstruction:
    action: InstructionAction
    target: Optional[str] = None
    value: Optional[str] = None
    direction: Optional[str] = None
    milliseconds: Optional[int] = None
    expect_navigation: bool = False
    label: Optional[str] = None


@dataclass(slots=True)
class StepRecord:
    step_number: int
    action: str
    assertion_passed: bool
    screenshot_path: Optional[str] = None
    bounding_box_delta: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None


@dataclass(slots=True)
class JourneySessionResult:
    status: str
    steps: List[StepRecord]
    deterministic_faults: List[Dict[str, Any]]
    video_path: Optional[str] = None
    trace_path: Optional[str] = None
    final_url: Optional[str] = None
    failure_reason: Optional[str] = None


def run_instruction_session(
    *,
    session_id: str,
    seed_url: str,
    instructions_text: str,
    viewport_mode: str = "desktop",
    headed: Optional[bool] = None,
) -> JourneySessionResult:
    """Execute a multi-step instruction workflow in a visible Playwright session."""
    from playwright.sync_api import sync_playwright

    instructions = parse_custom_instructions(instructions_text, seed_url)
    session_dir = EVIDENCE_DIR / session_id
    screenshots_dir = session_dir / "screenshots"
    session_dir.mkdir(parents=True, exist_ok=True)
    screenshots_dir.mkdir(parents=True, exist_ok=True)

    width, height = _viewport_dimensions(viewport_mode)
    headless = BROWSER_CONFIG.headless if headed is None else (not headed)
    trace_path = session_dir / "trace.zip"
    video_path = session_dir / "video.webm"

    def publish(event_type: str, message: str, payload: Optional[Dict[str, Any]] = None) -> None:
        emit_scan_event(
            event_type,
            message,
            {"session_id": session_id, **(payload or {})},
        )

    det_state = JourneyDeterministicState(
        session_id=session_id,
        target_url=seed_url,
        viewport_mode=viewport_mode,
        publish=publish,
    )
    pipeline = JourneyDeterministicPipeline(det_state)
    steps: List[StepRecord] = []
    status = "passed"
    failure_reason: Optional[str] = None
    final_url: Optional[str] = None

    publish("journey_started", f"Journey session started ({len(instructions)} steps)", {"headed": not headless})

    pw = sync_playwright().start()
    browser = pw.chromium.launch(
        headless=headless,
        slow_mo=BROWSER_CONFIG.slow_mo_ms,
        args=[f"--window-size={width},{height}"],
    )
    context = browser.new_context(
        viewport={"width": width, "height": height},
        screen={"width": width, "height": height},
        is_mobile=viewport_mode == "mobile",
        has_touch=viewport_mode == "mobile",
        user_agent=USER_AGENT,
        record_video_dir=str(session_dir),
        record_video_size={"width": width, "height": height},
    )
    context.tracing.start(screenshots=True, snapshots=True, sources=True)
    page = context.new_page()
    pipeline.attach(page)

    try:
        stop_after_step = False
        for step_number, instruction in enumerate(instructions, start=1):
            if stop_after_step:
                break
            screenshot_rel: Optional[str] = None
            assertion_passed = True
            delta: Dict[str, Any] = {}
            error: Optional[str] = None
            action_label = _describe_instruction(instruction)
            publish(
                "journey_step",
                f"Step {step_number}: {action_label}",
                {"step_number": step_number, "action": instruction.action},
            )
            try:
                if instruction.action == "swipe":
                    if not instruction.target:
                        raise ValueError("swipe requires a target")
                    delta = _verify_horizontal_swipe(
                        page,
                        target=instruction.target,
                        direction=instruction.direction or "left",
                        distance=instruction.milliseconds or 280,
                    )
                else:
                    before = _maybe_measure(page, instruction)
                    _execute_instruction(page, instruction)
                    after = _maybe_measure(page, instruction)
                    if before and after:
                        delta = _calculate_delta(before, after)

                if _requires_boundary_scan(instruction):
                    pipeline.run_boundary_checks(page)
            except Exception as exc:  # noqa: BLE001
                assertion_passed = False
                error = str(exc)
                status = "failed"
                failure_reason = error
                from .journey_deterministic import JourneyFault

                det_state.faults.append(
                    JourneyFault(
                        category="STATE_VALIDATION_FAILURE",
                        severity="HIGH",
                        message=f"{instruction.action} failed: {exc}",
                    )
                )
                publish("journey_step_failed", error, {"step_number": step_number})
            finally:
                shot = screenshots_dir / f"step_{step_number:03d}.png"
                try:
                    page.screenshot(path=str(shot), full_page=True)
                    screenshot_rel = _relative_evidence_path(shot)
                except Exception as shot_exc:  # noqa: BLE001
                    logger.debug("Screenshot failed step %s: %s", step_number, shot_exc)
                steps.append(
                    StepRecord(
                        step_number=step_number,
                        action=action_label,
                        assertion_passed=assertion_passed,
                        screenshot_path=screenshot_rel,
                        bounding_box_delta=delta,
                        error=error,
                    )
                )
                publish(
                    "journey_step_completed",
                    f"Step {step_number} {'passed' if assertion_passed else 'failed'}",
                    {
                        "step_number": step_number,
                        "assertion_passed": assertion_passed,
                        "screenshot_path": screenshot_rel,
                    },
                )
                if not assertion_passed:
                    status = "failed"
                    stop_after_step = True

        final_url = page.url
        if det_state.faults and status == "passed":
            status = "failed"
            failure_reason = det_state.faults[0].message
    except Exception as exc:  # noqa: BLE001
        status = "crashed"
        failure_reason = str(exc)
        publish("journey_crashed", str(exc), {})
    finally:
        try:
            context.tracing.stop(path=str(trace_path))
        except Exception as exc:  # noqa: BLE001
            logger.debug("Trace stop failed: %s", exc)
        context.close()
        browser.close()
        pw.stop()
        _finalize_video(session_dir, video_path)

    publish(
        "journey_completed",
        f"Journey finished with status {status}",
        {"status": status, "video_path": _relative_evidence_path(video_path)},
    )

    return JourneySessionResult(
        status=status,
        steps=steps,
        deterministic_faults=[f.to_dict() for f in det_state.faults],
        video_path=_relative_evidence_path(video_path) if video_path.exists() else None,
        trace_path=_relative_evidence_path(trace_path) if trace_path.exists() else None,
        final_url=final_url,
        failure_reason=failure_reason,
    )


def parse_custom_instructions(custom_instructions: str, target_url: str) -> List[ParsedInstruction]:
    cleaned = custom_instructions.strip()
    instructions: List[ParsedInstruction] = []
    if cleaned:
        try:
            instructions = _parse_json_instruction_block(cleaned)
        except (json.JSONDecodeError, ValueError):
            instructions = _parse_line_instruction_block(cleaned)
    if not instructions:
        instructions = [
            ParsedInstruction(action="goto", target=target_url),
            ParsedInstruction(action="checkpoint", label="landing"),
        ]
    if instructions[0].action != "goto":
        instructions.insert(0, ParsedInstruction(action="goto", target=target_url))
    return instructions


def looks_like_instruction_dsl(text: str) -> bool:
    if not text.strip():
        return False
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        first = re.sub(r"^(?:[-*]|\d+\.)\s*", "", line).split()[0].lower()
        if first in {
            "goto", "click", "fill", "press", "wait", "scroll", "swipe",
            "focus", "checkpoint", "assert", "assert_text", "assert_visible", "assert_url",
            "navigate", "open", "tap", "type", "check",
        }:
            return True
    return False


def map_changed_files_to_dom_targets(
    *,
    target_url: str,
    changed_files: List[str],
    viewport_mode: str = "desktop",
) -> List[str]:
    from playwright.sync_api import sync_playwright

    tokens = _extract_focus_tokens(changed_files)
    if not tokens:
        return []

    width, height = _viewport_dimensions(viewport_mode)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context(
            viewport={"width": width, "height": height},
            is_mobile=viewport_mode == "mobile",
            has_touch=viewport_mode == "mobile",
        )
        page = context.new_page()
        try:
            page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1200)
            descriptors = page.evaluate(
                """() => Array.from(document.querySelectorAll(
                  "button, a[href], input, textarea, [role='button']"
                )).map((node) => ({
                  tag: node.tagName.toLowerCase(),
                  text: (node.textContent || "").trim(),
                  ariaLabel: node.getAttribute("aria-label") || "",
                  placeholder: node.getAttribute("placeholder") || "",
                  id: node.id || "",
                  name: node.getAttribute("name") || "",
                  className: node.className || "",
                }))"""
            )
        finally:
            context.close()
            browser.close()

    matches: List[Tuple[int, str]] = []
    for descriptor in descriptors or []:
        searchable = " ".join(
            [
                descriptor.get("text", ""),
                descriptor.get("ariaLabel", ""),
                descriptor.get("placeholder", ""),
                descriptor.get("id", ""),
                descriptor.get("name", ""),
                descriptor.get("className", ""),
            ]
        ).lower()
        score = sum(1 for token in tokens if token in searchable)
        if not score:
            continue
        locator = _descriptor_to_locator(descriptor)
        if locator:
            matches.append((score, locator))

    ordered = [loc for _, loc in sorted(matches, key=lambda item: item[0], reverse=True)]
    deduped: List[str] = []
    seen: set[str] = set()
    for locator in ordered:
        if locator in seen:
            continue
        seen.add(locator)
        deduped.append(locator)
    return deduped[:8]


def build_pr_test_instructions(
    *,
    target_url: str,
    changed_files: List[str],
    matched_locators: List[str],
    custom_instructions: str = "",
) -> str:
    lines = [f"goto {target_url}", "checkpoint"]
    for locator in matched_locators:
        lines.append(f"focus {locator}")
        lines.append(f"assert_visible {locator}")
        lines.append("checkpoint")
    if changed_files and not matched_locators:
        lines.append("assert_visible selector=body")
        lines.append("checkpoint")
    if custom_instructions.strip():
        lines.append(custom_instructions.strip())
    return "\n".join(lines)


# ------------------------------------------------------------------ #
# Internal execution helpers
# ------------------------------------------------------------------ #
def _execute_instruction(page: Page, instruction: ParsedInstruction) -> None:
    if instruction.action == "goto":
        if not instruction.target:
            raise ValueError("goto requires a target URL")
        page.goto(instruction.target, wait_until="domcontentloaded", timeout=30000)
        _soft_wait(page)
        return

    if instruction.action == "click":
        locator = resolve_locator(page, instruction.target)
        if instruction.expect_navigation:
            with page.expect_navigation(wait_until="domcontentloaded", timeout=15000):
                locator.click(timeout=8000)
        else:
            locator.click(timeout=8000)
            _soft_wait(page)
        return

    if instruction.action == "fill":
        if instruction.value is None:
            raise ValueError("fill requires a value")
        resolve_locator(page, instruction.target).fill(instruction.value, timeout=8000)
        return

    if instruction.action == "press":
        key = instruction.value or instruction.target
        if not key:
            raise ValueError("press requires a key")
        if instruction.target and instruction.value:
            resolve_locator(page, instruction.target).press(instruction.value)
        else:
            page.keyboard.press(key)
        _soft_wait(page)
        return

    if instruction.action == "wait":
        page.wait_for_timeout(instruction.milliseconds or DEFAULT_WAIT_MS)
        return

    if instruction.action == "assert_text":
        expected = instruction.value or instruction.target
        if not expected:
            raise ValueError("assert_text requires text")
        expect(page.get_by_text(expected, exact=False).first).to_be_visible(timeout=8000)
        return

    if instruction.action == "assert_visible":
        if instruction.target:
            expect(resolve_locator(page, instruction.target)).to_be_visible(timeout=8000)
        elif instruction.value:
            expect(page.get_by_text(instruction.value, exact=False).first).to_be_visible(timeout=8000)
        else:
            raise ValueError("assert_visible requires a target")
        return

    if instruction.action == "assert_url":
        expected = instruction.value or instruction.target
        if not expected:
            raise ValueError("assert_url requires a URL fragment")
        expect(page).to_have_url(re.compile(re.escape(expected)), timeout=8000)
        return

    if instruction.action == "scroll":
        _scroll(page, instruction)
        return

    if instruction.action == "focus":
        locator = resolve_locator(page, instruction.target)
        locator.scroll_into_view_if_needed()
        try:
            locator.hover(timeout=3000)
        except Exception:
            pass
        return

    if instruction.action == "checkpoint":
        _soft_wait(page)
        return

    raise ValueError(f"Unsupported action {instruction.action}")


def resolve_locator(page: Page, target: Optional[str]):
    if not target:
        raise ValueError("Action requires a locator target")

    role_match = re.fullmatch(r"role=(?P<role>[\w-]+)(?:\[name=(?P<name>.+)\])?", target)
    if role_match:
        role_name = role_match.group("role")
        accessible_name = role_match.group("name")
        clean_name = accessible_name.strip("\"'") if accessible_name else None
        return page.get_by_role(role_name, name=clean_name).first

    for prefix, builder in (
        ("label=", lambda raw: page.get_by_label(raw).first),
        ("placeholder=", lambda raw: page.get_by_placeholder(raw).first),
        ("text=", lambda raw: page.get_by_text(raw, exact=False).first),
        ("testid=", lambda raw: page.get_by_test_id(raw).first),
        ("id=", lambda raw: page.locator(f"#{raw}").first),
        ("name=", lambda raw: page.locator(f"[name='{raw}']").first),
        ("selector=", lambda raw: page.locator(raw).first),
    ):
        if target.startswith(prefix):
            return builder(target[len(prefix) :].strip("\"'"))

    if target.startswith(("#", ".", "[", "//")):
        return page.locator(target).first

    return page.get_by_text(target, exact=False).first


def _verify_horizontal_swipe(
    page: Page,
    *,
    target: str,
    direction: str,
    distance: int,
) -> Dict[str, Any]:
    before = _measure_target(page, target)
    locator = resolve_locator(page, target)
    handle = locator.element_handle()
    if handle is None:
        raise StateValidationFailure(f"Target '{target}' not attached to DOM")
    box = handle.bounding_box()
    if box is None:
        raise StateValidationFailure(f"Target '{target}' has no bounding box")

    center_x = box["x"] + box["width"] / 2
    center_y = box["y"] + box["height"] / 2
    delta_px = max(distance, 50)
    step_dir = -1 if direction.lower() == "left" else 1

    page.mouse.move(center_x, center_y)
    page.mouse.down()
    for index in range(1, 9):
        next_x = center_x + (delta_px * step_dir * index / 8)
        page.mouse.move(next_x, center_y, steps=2)
        page.wait_for_timeout(20)
    page.mouse.up()

    locator.evaluate(
        """(node, payload) => {
            const amount = Math.abs(payload.distance);
            const left = payload.direction === "left" ? amount : -amount;
            if (typeof node.scrollBy === "function") node.scrollBy({ left, behavior: "auto" });
        }""",
        {"direction": direction.lower(), "distance": delta_px},
    )
    _soft_wait(page)
    after = _measure_target(page, target)
    result = _calculate_delta(before, after)
    effective_dx = abs(
        float(result.get("delta_child_x") or result.get("delta_scroll_left") or result.get("delta_x") or 0)
    )
    if effective_dx < BROWSER_CONFIG.swipe_min_delta_px:
        raise StateValidationFailure(
            f"Horizontal swipe on '{target}' did not move content "
            f"(delta_x={effective_dx:.1f}px, need >={BROWSER_CONFIG.swipe_min_delta_px})"
        )
    return result


def _scroll(page: Page, instruction: ParsedInstruction) -> None:
    distance = instruction.milliseconds or 500
    direction = (instruction.direction or "down").lower()
    signed = distance if direction in {"down", "right"} else -distance
    if instruction.target:
        resolve_locator(page, instruction.target).evaluate(
            """(node, payload) => {
                if (payload.direction === "left" || payload.direction === "right")
                  node.scrollBy({ left: payload.distance, behavior: "auto" });
                else node.scrollBy({ top: payload.distance, behavior: "auto" });
            }""",
            {"direction": direction, "distance": signed},
        )
    elif direction in {"left", "right"}:
        page.mouse.wheel(signed, 0)
    else:
        page.mouse.wheel(0, signed)
    _soft_wait(page)


def _measure_target(page: Page, target: str) -> Dict[str, Any]:
    locator = resolve_locator(page, target)
    locator.scroll_into_view_if_needed()
    return locator.evaluate(
        """(node) => {
            const rect = node.getBoundingClientRect();
            const child = node.firstElementChild;
            const childRect = child ? child.getBoundingClientRect() : null;
            return {
              x: Math.round(rect.x), y: Math.round(rect.y),
              width: Math.round(rect.width), height: Math.round(rect.height),
              scroll_left: Math.round(node.scrollLeft || 0),
              scroll_top: Math.round(node.scrollTop || 0),
              child_x: childRect ? Math.round(childRect.x) : null,
              child_y: childRect ? Math.round(childRect.y) : null,
            };
        }"""
    )


def _calculate_delta(before: Dict[str, Any], after: Dict[str, Any]) -> Dict[str, Any]:
    fields = ("x", "y", "width", "height", "scroll_left", "scroll_top", "child_x", "child_y")
    delta: Dict[str, Any] = {}
    for name in fields:
        b, a = before.get(name), after.get(name)
        if isinstance(b, (int, float)) and isinstance(a, (int, float)):
            delta[f"before_{name}"] = float(b)
            delta[f"after_{name}"] = float(a)
            delta[f"delta_{name}"] = round(float(a) - float(b), 2)
    return delta


def _maybe_measure(page: Page, instruction: ParsedInstruction) -> Dict[str, Any]:
    if not instruction.target or instruction.action in {"assert_text", "assert_url", "wait", "checkpoint"}:
        return {}
    try:
        return _measure_target(page, instruction.target)
    except Exception:
        return {}


def _requires_boundary_scan(instruction: ParsedInstruction) -> bool:
    return instruction.action in {"goto", "click", "scroll", "swipe", "checkpoint"}


def _soft_wait(page: Page) -> None:
    try:
        page.wait_for_load_state("networkidle", timeout=4000)
    except Exception:
        page.wait_for_timeout(DEFAULT_WAIT_MS)


def _viewport_dimensions(viewport_mode: str) -> Tuple[int, int]:
    if viewport_mode == "mobile":
        return BROWSER_CONFIG.journey_viewport_mobile
    return BROWSER_CONFIG.journey_viewport_desktop


def _relative_evidence_path(path: Path) -> str:
    try:
        return path.relative_to(BACKEND_DIR.parent).as_posix()
    except ValueError:
        return path.as_posix()


def _finalize_video(session_dir: Path, final_video_path: Path) -> None:
    recordings = sorted(session_dir.glob("*.webm"))
    if not recordings:
        return
    source = recordings[0]
    if source != final_video_path:
        if final_video_path.exists():
            final_video_path.unlink()
        source.rename(final_video_path)


def _describe_instruction(instruction: ParsedInstruction) -> str:
    parts = [instruction.action]
    if instruction.target:
        parts.append(f"target={instruction.target}")
    if instruction.value:
        parts.append(f"value={instruction.value}")
    if instruction.direction:
        parts.append(f"direction={instruction.direction}")
    if instruction.milliseconds:
        parts.append(f"ms={instruction.milliseconds}")
    return " ".join(parts)


def _parse_json_instruction_block(block: str) -> List[ParsedInstruction]:
    payload = json.loads(block)
    if isinstance(payload, dict):
        steps = payload.get("steps")
        if not isinstance(steps, list):
            raise ValueError("JSON instruction object must contain steps array")
        raw_steps = steps
    elif isinstance(payload, list):
        raw_steps = payload
    else:
        raise ValueError("JSON must be array or object with steps")
    return [_instruction_from_mapping(step) for step in raw_steps]


def _parse_line_instruction_block(block: str) -> List[ParsedInstruction]:
    instructions: List[ParsedInstruction] = []
    for raw_line in block.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        line = re.sub(r"^(?:[-*]|\d+\.)\s*", "", line)
        tokens = shlex.split(line)
        if not tokens:
            continue
        action = _normalize_action(tokens[0])
        arguments: Dict[str, str] = {}
        positionals: List[str] = []
        for token in tokens[1:]:
            if "=" in token:
                key, value = token.split("=", 1)
                arguments[key.lower()] = value
            else:
                positionals.append(token)
        instructions.append(_instruction_from_tokens(action, arguments, positionals))
    return instructions


def _instruction_from_mapping(payload: Any) -> ParsedInstruction:
    if not isinstance(payload, dict):
        raise ValueError("Each instruction must be a mapping")
    action = _normalize_action(str(payload["action"]))
    milliseconds = payload.get("milliseconds")
    return ParsedInstruction(
        action=action,
        target=payload.get("target"),
        value=payload.get("value"),
        direction=payload.get("direction"),
        milliseconds=int(milliseconds) if milliseconds is not None else None,
        expect_navigation=bool(payload.get("expect_navigation", False)),
        label=payload.get("label"),
    )


def _instruction_from_tokens(
    action: InstructionAction,
    arguments: Dict[str, str],
    positionals: List[str],
) -> ParsedInstruction:
    target = arguments.get("target")
    value = arguments.get("value")
    direction = arguments.get("direction")
    milliseconds = arguments.get("ms") or arguments.get("milliseconds") or arguments.get("distance")

    if action == "goto" and not target and positionals:
        target = positionals[0]
    elif action in {"click", "focus", "assert_visible", "swipe"} and not target:
        target = positionals[0] if positionals else None
    elif action == "fill":
        target = target or arguments.get("label") or arguments.get("placeholder") or arguments.get("selector")
    elif action == "assert_text" and not value:
        value = " ".join(positionals) if positionals else target
    elif action == "press" and not value:
        value = positionals[0] if positionals else target

    locator_arg = _locator_target_from_arguments(arguments)
    if not target and locator_arg:
        target = locator_arg
    if target and arguments.get("selector") and action in {"click", "focus", "scroll", "swipe"}:
        target = f"selector={arguments['selector']}"

    return ParsedInstruction(
        action=action,
        target=target,
        value=value,
        direction=direction,
        milliseconds=int(milliseconds) if milliseconds else None,
        expect_navigation=arguments.get("expect_navigation", "false").lower() == "true",
        label=arguments.get("label"),
    )


def _normalize_action(value: str) -> InstructionAction:
    aliases = {
        "navigate": "goto",
        "open": "goto",
        "tap": "click",
        "type": "fill",
        "pause": "wait",
        "sleep": "wait",
        "check": "checkpoint",
        "assert": "assert_visible",
    }
    normalized = aliases.get(value.lower(), value.lower())
    allowed = {
        "goto", "click", "fill", "press", "wait", "assert_text", "assert_visible",
        "assert_url", "scroll", "swipe", "focus", "checkpoint",
    }
    if normalized not in allowed:
        raise ValueError(f"Unsupported instruction action '{value}'")
    return normalized  # type: ignore[return-value]


def _locator_target_from_arguments(arguments: Dict[str, str]) -> Optional[str]:
    if "role" in arguments:
        role_name = arguments["role"]
        accessible_name = arguments.get("name")
        if accessible_name:
            return f"role={role_name}[name={json.dumps(accessible_name)}]"
        return f"role={role_name}"
    for key in ("label", "placeholder", "text", "selector", "id", "name", "testid"):
        if key in arguments:
            return f"{key}={arguments[key]}"
    return None


def _descriptor_to_locator(descriptor: Dict[str, str]) -> Optional[str]:
    tag = descriptor.get("tag", "")
    aria = (descriptor.get("ariaLabel") or "").strip()
    text = (descriptor.get("text") or "").strip()
    placeholder = (descriptor.get("placeholder") or "").strip()
    element_id = (descriptor.get("id") or "").strip()
    name = (descriptor.get("name") or "").strip()

    if tag == "button" and (aria or text):
        return f"role=button[name={json.dumps(aria or text)}]"
    if tag == "a" and (aria or text):
        return f"role=link[name={json.dumps(aria or text)}]"
    if placeholder:
        return f"placeholder={placeholder}"
    if aria:
        return f"label={aria}"
    if element_id:
        return f"id={element_id}"
    if name:
        return f"name={name}"
    if text:
        return f"text={text}"
    return None


def _extract_focus_tokens(changed_files: List[str]) -> List[str]:
    generic = {
        "src", "app", "index", "page", "pages", "component", "components",
        "view", "views", "test", "tests", "spec", "styles", "css", "scss",
        "ts", "tsx", "js", "jsx", "py",
    }
    tokens: List[str] = []
    for file_name in changed_files:
        stem = Path(file_name).stem
        parts = re.split(r"[/_.\-]+", stem)
        for part in parts:
            subparts = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?=[A-Z]|$)|\d+", part)
            for token in subparts or [part]:
                lowered = token.lower()
                if len(lowered) < 3 or lowered in generic:
                    continue
                tokens.append(lowered)
    seen: set[str] = set()
    deduped: List[str] = []
    for token in tokens:
        if token in seen:
            continue
        seen.add(token)
        deduped.append(token)
    return deduped
