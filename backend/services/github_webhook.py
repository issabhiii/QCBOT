"""GitHub pull-request webhook helpers for PR-driven QC runs."""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List

import httpx

from ..logging_config import get_logger
from .journey_engine import build_pr_test_instructions, map_changed_files_to_dom_targets

logger = get_logger(__name__)


def extract_testing_intent(markdown_body: str) -> Dict[str, str]:
    code_blocks = re.findall(r"```(?:qcbot|qcbot|json|yaml|yml)?\s*([\s\S]*?)```", markdown_body, flags=re.IGNORECASE)
    for block in code_blocks:
        intent = _parse_intent_block(block)
        if intent:
            return intent
    return _parse_intent_block(markdown_body)


def _parse_intent_block(text: str) -> Dict[str, str]:
    stripped = text.strip()
    if not stripped:
        return {}

    try:
        payload = json.loads(stripped)
        if isinstance(payload, dict):
            return {str(k): str(v) if not isinstance(v, str) else v for k, v in payload.items()}
    except json.JSONDecodeError:
        pass

    intent: Dict[str, str] = {}
    custom_lines: List[str] = []
    in_custom = False
    for raw_line in stripped.splitlines():
        line = raw_line.strip()
        if not line:
            if in_custom:
                custom_lines.append("")
            continue
        key_match = re.match(
            r"^(target_url|viewport_mode|custom_instructions|deployment_url)\s*:\s*(.*)$",
            line,
            flags=re.IGNORECASE,
        )
        if key_match:
            key = key_match.group(1).lower()
            value = key_match.group(2)
            if key == "custom_instructions":
                in_custom = True
                if value:
                    custom_lines.append(value)
            else:
                intent[key] = value
                in_custom = False
            continue
        if in_custom:
            custom_lines.append(re.sub(r"^(?:[-*]|\d+\.)\s*", "", line))
    if custom_lines:
        intent["custom_instructions"] = "\n".join(custom_lines).strip()
    return intent


def parse_changed_files(diff_text: str) -> List[str]:
    changed: List[str] = []
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            match = re.match(r"diff --git a/(.+?) b/(.+)$", line)
            if match:
                changed.append(match.group(2))
    return changed


def fetch_github_diff(diff_url: str) -> str:
    headers = {"Accept": "application/vnd.github.v3.diff"}
    token = os.getenv("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    timeout = httpx.Timeout(15.0, connect=5.0)
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        response = client.get(diff_url, headers=headers)
        response.raise_for_status()
        return response.text


async def fetch_github_diff_async(diff_url: str) -> str:
    headers = {"Accept": "application/vnd.github.v3.diff"}
    token = os.getenv("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    timeout = httpx.Timeout(15.0, connect=5.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        response = await client.get(diff_url, headers=headers)
        response.raise_for_status()
        return response.text


def build_pr_scan_payload(
    *,
    pull_request: Dict[str, Any],
    diff_text: str,
) -> Dict[str, Any]:
    body = pull_request.get("body") or ""
    intent = extract_testing_intent(body)
    target_url = intent.get("target_url") or intent.get("deployment_url")
    if not target_url:
        raise ValueError("PR body must define target_url in a qcbot/qcbot code block")

    viewport_mode = intent.get("viewport_mode", "desktop")
    if viewport_mode not in {"desktop", "mobile"}:
        raise ValueError("viewport_mode must be desktop or mobile")

    changed_files = parse_changed_files(diff_text)
    matched_locators = map_changed_files_to_dom_targets(
        target_url=target_url,
        changed_files=changed_files,
        viewport_mode=viewport_mode,
    )
    instructions = build_pr_test_instructions(
        target_url=target_url,
        changed_files=changed_files,
        matched_locators=matched_locators,
        custom_instructions=intent.get("custom_instructions", ""),
    )
    return {
        "target_url": target_url,
        "viewport_mode": viewport_mode,
        "custom_instructions": instructions,
        "changed_files": changed_files,
        "matched_locators": matched_locators,
        "pr_title": pull_request.get("title"),
        "pr_number": pull_request.get("number"),
    }


def format_pr_review_comment(
    *,
    report: Dict[str, Any],
    changed_files: List[str],
    matched_locators: List[str],
) -> str:
    """Markdown comment for GitHub PR review."""
    lines = [
        "## QC Bot — Production Readiness Report",
        "",
        f"**Status:** `{report.get('status', 'unknown')}`",
        f"**Target:** {report.get('target', '')}",
        "",
        "### PR scope",
        "",
    ]
    if changed_files:
        lines.append("| Changed file |")
        lines.append("|---|")
        for path in changed_files[:20]:
            lines.append(f"| `{path}` |")
        if len(changed_files) > 20:
            lines.append(f"| _…and {len(changed_files) - 20} more_ |")
    else:
        lines.append("_No changed files parsed from diff._")

    lines.extend(["", "### Runtime locators matched from diff", ""])
    if matched_locators:
        for locator in matched_locators:
            lines.append(f"- `{locator}`")
    else:
        lines.append("_No DOM locators matched — ran landing checkpoint only._")

    journey = report.get("journey_results") or []
    if journey:
        lines.extend(["", "### Journey results", ""])
        lines.append("| Test | Status | Video |")
        lines.append("|---|---|---|")
        for item in journey:
            video = item.get("video_path") or "—"
            lines.append(f"| {item.get('test', 'journey')[:60]} | `{item.get('status')}` | `{video}` |")

    findings = report.get("findings") or []
    blockers = [f for f in findings if f.get("severity") in ("CRITICAL", "HIGH")]
    if blockers:
        lines.extend(["", "### Blockers", ""])
        for finding in blockers[:15]:
            lines.append(f"- **{finding.get('title')}** — {finding.get('description', '')[:200]}")

    evidence = report.get("journey_evidence") or {}
    if evidence.get("trace_path"):
        lines.extend(["", f"Trace artifact: `{evidence['trace_path']}`"])

    lines.extend(["", "---", "_Generated by QC Bot_"])
    return "\n".join(lines)
