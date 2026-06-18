"""Enrich findings with actionable root-cause analysis.

Generic descriptions like 'horizontal overflow caused by element wider than viewport'
add no value. This module derives selector, measured widths, probable CSS cause,
and a concrete fix from layout evidence.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..models import Finding, FindingType


def enrich_root_causes(findings: List[Finding]) -> None:
    """Populate root_cause and suggested_fix on findings (mutates in place)."""
    for finding in findings:
        if finding.type in (FindingType.LAYOUT, FindingType.RESPONSIVE):
            _enrich_layout(finding)
        elif finding.type == FindingType.FUNCTIONAL and "non-functional" in finding.title.lower():
            _enrich_dead_control(finding)


def _enrich_layout(finding: Finding) -> None:
    title = finding.title.lower()
    ev = finding.evidence or {}

    if "horizontal overflow" in title:
        _enrich_page_overflow(finding, ev)
    elif "extends beyond" in title or "responsive overflow" in title:
        _enrich_element_overflow(finding, ev)
    elif "clipped" in title:
        finding.root_cause = (
            f"Text in `{finding.selector or 'element'}` is clipped by overflow:hidden "
            f"or a fixed height at the {finding.viewport or 'current'} breakpoint."
        )
        finding.suggested_fix = finding.suggested_fix or (
            "Remove overflow:hidden, increase line-height, or allow text wrapping."
        )


def _enrich_page_overflow(finding: Finding, ev: Dict[str, Any]) -> None:
    viewport_w = ev.get("viewport_width") or ev.get("viewportWidth")
    scroll_w = ev.get("scroll_width") or ev.get("scrollWidth")
    overflow_px = (scroll_w - viewport_w) if scroll_w and viewport_w else None

    selector = ev.get("root_selector") or finding.selector or "document"
    finding.root_cause = (
        f"Page scroll width ({scroll_w}px) exceeds viewport ({viewport_w}px)"
        + (f" by {overflow_px}px." if overflow_px else ".")
    )
    if selector and selector != "document":
        finding.root_cause += f" Offending element: `{selector}`."

    cause_parts: List[str] = []
    if ev.get("computed_width"):
        cause_parts.append(f"width: {ev['computed_width']}")
    if ev.get("computed_min_width"):
        cause_parts.append(f"min-width: {ev['computed_min_width']}")
    if ev.get("computed_margin_left"):
        cause_parts.append(f"margin-left: {ev['computed_margin_left']}")
    if cause_parts:
        finding.root_cause += f" Probable CSS: {', '.join(cause_parts)}."

    finding.suggested_fix = finding.suggested_fix or (
        "Use max-width: 100% on wide containers, remove fixed pixel widths, "
        "and add overflow-x: hidden on body only after fixing the root element."
    )


def _enrich_element_overflow(finding: Finding, ev: Dict[str, Any]) -> None:
    selector = finding.selector or ev.get("selector") or "unknown"
    element_w = ev.get("width") or ev.get("right")
    viewport_w = ev.get("viewport_width") or ev.get("viewportWidth")
    overflow_px: Optional[int] = None
    if element_w and viewport_w:
        try:
            overflow_px = int(element_w) - int(viewport_w)
        except (TypeError, ValueError):
            overflow_px = None

    finding.root_cause = (
        f"Selector: `{selector}`\n"
        f"Width: {element_w}px\n"
        f"Viewport: {viewport_w}px"
    )
    if overflow_px and overflow_px > 0:
        finding.root_cause += f"\nOverflow: +{overflow_px}px"

    css_hint = _infer_css_cause(ev)
    if css_hint:
        finding.root_cause += f"\nCause: {css_hint}"

    finding.suggested_fix = finding.suggested_fix or (
        "Use max-width: 100%, replace fixed widths with responsive units, "
        "and audit margin/padding at this breakpoint."
    )


def _enrich_dead_control(finding: Finding) -> None:
    selector = finding.selector or "control"
    label = (finding.evidence or {}).get("text") or selector
    signals = (finding.evidence or {}).get("change_signals") or []
    finding.root_cause = (
        f"Control `{label}` ({selector}) produced no observable change after click. "
        f"Checked: URL, network, DOM, ARIA, classes, visual diff — none changed."
    )
    if signals:
        finding.root_cause += f" Signals absent: {', '.join(signals)}."
    finding.suggested_fix = finding.suggested_fix or (
        "Wire a click handler, add navigation target, or remove misleading button styling."
    )


def _infer_css_cause(ev: Dict[str, Any]) -> str:
    if ev.get("css_cause"):
        return str(ev["css_cause"])
    width = ev.get("width")
    min_w = ev.get("min_width") or ev.get("minWidth")
    margin = ev.get("margin_left") or ev.get("marginLeft")
    if width and min_w:
        return "Fixed/min width combined with horizontal margin"
    if width:
        return "Fixed width wider than viewport"
    if margin:
        return f"Horizontal margin ({margin}) pushing element past viewport"
    return "Fixed width or min-width without max-width constraint"
