"""Accessibility analysis.

Two complementary strategies are provided:

* :func:`map_axe_results` converts results from the industry-standard **axe-core**
  engine (run inside the browser by :mod:`playwright_service`) into findings.
* :func:`analyze_html` is a dependency-light, fully offline fallback built on
  BeautifulSoup. It catches the most common WCAG issues (missing alt text,
  unlabelled form controls, links/buttons without accessible names, missing
  ``lang`` and duplicate ids) when a browser/axe is unavailable.

The two share the same :class:`~backend.models.Finding` output, so downstream
agents are agnostic to which path produced a result.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..config import BACKEND_DIR
from ..logging_config import get_logger
from ..models import Finding, FindingType, Severity
from .finding_trace import get_trace

logger = get_logger(__name__)

_TAILWIND_RE = re.compile(
    r"\b(mt-\d+|mb-\d+|w-\[[^\]]+\]|min-h-screen|h-screen|overflow-hidden)\b"
)
_HIDDEN_STYLE_RE = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0|clip\s*:\s*rect\(|"
    r"width\s*:\s*0|height\s*:\s*0|max-height\s*:\s*0|max-width\s*:\s*0",
    re.IGNORECASE,
)
_HIDDEN_CLASS_MARKERS = (
    "sr-only",
    "visually-hidden",
    "screen-reader",
    "screenreader",
    "d-none",
    "hidden",
    "u-hidden",
    "offscreen",
    "skip-link",
)
_THIRD_PARTY_HIDDEN_CONTROL_MARKERS = (
    "g-recaptcha",
    "grecaptcha",
    "hcaptcha",
    "h-captcha",
    "cf-turnstile",
    "turnstile",
)

# axe ``impact`` -> our severity scale (capped — a11y never inflates readiness).
_IMPACT_TO_SEVERITY = {
    "critical": Severity.MEDIUM,
    "serious": Severity.LOW,
    "moderate": Severity.LOW,
    "minor": Severity.INFO,
}

_VENDORED_AXE = BACKEND_DIR / "vendor" / "axe.min.js"


def get_axe_script() -> Optional[str]:
    """Return the axe-core source if vendored locally, else ``None``.

    Vendoring keeps the platform fully offline. Drop ``axe.min.js`` into
    ``backend/vendor/`` to enable the in-browser audit; otherwise the DOM
    fallback in :func:`analyze_html` is used.
    """
    if _VENDORED_AXE.is_file():
        try:
            return _VENDORED_AXE.read_text(encoding="utf-8")
        except OSError as exc:  # pragma: no cover
            logger.warning("Could not read vendored axe-core: %s", exc)
    return None


def map_axe_results(results: Dict[str, Any], page_url: str) -> List[Finding]:
    """Convert raw axe-core results into findings."""
    findings: List[Finding] = []
    for violation in results.get("violations", []):
        impact = (violation.get("impact") or "moderate").lower()
        severity = _IMPACT_TO_SEVERITY.get(impact, Severity.MEDIUM)
        nodes = violation.get("nodes", []) or [{}]
        for node in nodes[:5]:  # cap noise per rule
            targets = node.get("target", [])
            selector = targets[0] if targets else None
            findings.append(
                Finding(
                    type=FindingType.ACCESSIBILITY,
                    severity=severity,
                    title=violation.get("help", violation.get("id", "Accessibility issue")),
                    description=violation.get("description", ""),
                    recommendation=f"See {violation.get('helpUrl', 'WCAG guidance')}.",
                    page_url=page_url,
                    selector=selector,
                    evidence=_axe_node_evidence(violation, node),
                )
            )
    return findings


def _axe_node_evidence(violation: Dict[str, Any], node: Dict[str, Any]) -> Dict[str, Any]:
    html = (node.get("html") or "")[:500]
    rule_id = violation.get("id", "")
    evidence: Dict[str, Any] = {
        "rule_id": rule_id,
        "impact": (violation.get("impact") or "moderate").lower(),
        "html": html[:300],
        "outer_html": html,
        "detector": "axe-core",
        "creation_reason": f"axe rule {rule_id} violation",
    }
    if "label" in rule_id.lower() or "label" in (violation.get("help") or "").lower():
        evidence.update(_parse_form_field_from_html(html))
    return evidence


def _parse_form_field_from_html(html: str) -> Dict[str, Any]:
    """Best-effort extraction of form field attrs from axe node HTML snippet."""
    attrs: Dict[str, Any] = {}
    for name in ("type", "placeholder", "aria-label", "aria-labelledby", "name", "id"):
        match = re.search(rf'{name}=["\']([^"\']*)["\']', html, re.IGNORECASE)
        if match:
            key = name.replace("-", "_")
            attrs[key] = match.group(1)
    tag_match = re.match(r"<(\w+)", html.strip())
    if tag_match:
        attrs["tag_name"] = tag_match.group(1).lower()
    return attrs


def build_accessibility_summary(findings: List[Finding], pages: List) -> Dict[str, Any]:
    """Build accessibility summary for the report."""
    a11y = [f for f in findings if f.type == FindingType.ACCESSIBILITY]
    by_impact: Dict[str, int] = {"critical": 0, "serious": 0, "moderate": 0, "minor": 0}
    by_rule: Dict[str, int] = {}
    pages_affected = sorted({f.page_url for f in a11y if f.page_url})

    for f in a11y:
        impact = (f.evidence or {}).get("impact", "moderate")
        by_impact[impact] = by_impact.get(impact, 0) + 1
        rule_id = (f.evidence or {}).get("rule_id", f.title)
        by_rule[rule_id] = by_rule.get(rule_id, 0) + 1

    top_rules = sorted(by_rule.items(), key=lambda x: -x[1])[:10]
    return {
        "total_violations": len(a11y),
        "by_impact": by_impact,
        "top_rules": [{"rule_id": r, "count": c} for r, c in top_rules],
        "top_affected_pages": pages_affected[:10],
        "wcag_engine": "axe-core" if any(p.accessibility_violations for p in pages) else "dom-fallback",
    }


# --------------------------------------------------------------------------- #
# Offline DOM fallback (BeautifulSoup)
# --------------------------------------------------------------------------- #
def analyze_html(html: str, page_url: str) -> List[Finding]:
    """Rule-based accessibility audit of raw HTML (offline fallback)."""
    try:
        from bs4 import BeautifulSoup  # type: ignore
    except Exception:  # pragma: no cover - import guard
        logger.warning("BeautifulSoup unavailable; skipping HTML a11y fallback")
        return []

    soup = BeautifulSoup(html, "html.parser")
    findings: List[Finding] = []

    findings.extend(_check_images(soup, page_url))
    findings.extend(_check_form_controls(soup, page_url))
    findings.extend(_check_links_buttons(soup, page_url))
    findings.extend(_check_document(soup, page_url))
    findings.extend(_check_duplicate_ids(soup, page_url))
    trace = get_trace()
    if trace:
        for finding in findings:
            detector = (finding.evidence or {}).get("detector", "accessibility_analyzer")
            trace.log_raw_observation(
                finding,
                detector=detector,
                reason=(finding.evidence or {}).get("creation_reason", "accessibility rule matched"),
            )
    return findings


def _dom_context_for_element(el) -> Dict[str, Any]:
    """Build a structured DOM context dict for attribution."""
    classes = list(el.get("class") or [])
    text = el.get_text(strip=True)[:60] if el.get_text else ""
    parents: List[str] = []
    for parent in el.parents:
        if parent.name in ("html", "[document]", None):
            break
        label = parent.name or "unknown"
        if parent.get("id"):
            label += f"#{parent['id']}"
        elif parent.get("class"):
            label += "." + ".".join(list(parent.get("class"))[:2])
        parents.append(label)
        if len(parents) >= 4:
            break
    tailwind = _TAILWIND_RE.findall(" ".join(classes)) if classes else []
    return {
        "tag": el.name,
        "id": el.get("id"),
        "classes": classes,
        "text_snippet": text or None,
        "parent_hierarchy": list(reversed(parents)),
        "tailwind_classes": tailwind,
    }


def _check_images(soup, page_url: str) -> List[Finding]:
    findings: List[Finding] = []
    for img in soup.find_all("img"):
        if not img.has_attr("alt") and not _is_decorative(img):
            dom_ctx = _dom_context_for_element(img)
            findings.append(
                Finding(
                    type=FindingType.ACCESSIBILITY,
                    severity=Severity.HIGH,
                    title="Image missing alt text",
                    description="An image has no alt attribute for screen readers.",
                    recommendation='Add alt text, or alt="" for purely decorative images.',
                    page_url=page_url,
                    selector=_selector_for(img),
                    evidence={
                        "src": img.get("src", "")[:200],
                        "html": str(img)[:300],
                        "dom_context": dom_ctx,
                    },
                )
            )
    return findings


def _check_form_controls(soup, page_url: str) -> List[Finding]:
    findings: List[Finding] = []
    label_for = {
        lbl.get("for") for lbl in soup.find_all("label") if lbl.get("for")
    }
    for field in soup.find_all(["input", "select", "textarea"]):
        if field.name == "input" and (field.get("type") or "").lower() in {
            "hidden",
            "submit",
            "button",
            "reset",
            "image",
        }:
            continue
        has_label = (
            field.get("aria-label")
            or field.get("aria-labelledby")
            or field.get("title")
            or (field.get("id") and field.get("id") in label_for)
            or field.find_parent("label") is not None
        )
        if not has_label:
            dom_ctx = _dom_context_for_element(field)
            visibility = _field_visibility_state(field)
            location = _location_hint(dom_ctx, field)
            evidence = _form_control_evidence(field, dom_ctx, visibility)
            if _is_third_party_hidden_form_control(field, dom_ctx, visibility):
                continue

            if visibility in ("hidden", "inactive"):
                title = "Hidden form control missing label"
                severity = Severity.LOW
                description = (
                    f"A hidden/offscreen <{field.name}> ({location}) has no associated label. "
                    "This control is not visible in the page screenshot."
                )
                evidence["skip_screenshot"] = True
                evidence["dom_only"] = True
                evidence["creation_reason"] = "unlabeled form control detected in hidden/offscreen DOM"
                recommendation = "Add a <label for>, aria-label or wrap the control in a label."
            else:
                title = "Form control missing label"
                severity = Severity.LOW
                placeholder = evidence.get("placeholder")
                if placeholder:
                    description = (
                        f"A visible <{field.name}> ({location}) only has placeholder text "
                        f"'{placeholder}' and no associated label."
                    )
                    evidence["creation_reason"] = "placeholder-only form control with no associated label"
                    recommendation = (
                        "Add a persistent visible label or aria-label; placeholder text alone is not enough."
                    )
                else:
                    description = (
                        f"A visible <{field.name}> ({location}) has no associated label."
                    )
                    evidence["creation_reason"] = "visible unlabeled form control in DOM"
                    recommendation = "Add a <label for>, aria-label or wrap the control in a label."

            findings.append(
                Finding(
                    type=FindingType.ACCESSIBILITY,
                    severity=severity,
                    title=title,
                    description=description,
                    recommendation=recommendation,
                    page_url=page_url,
                    selector=_selector_for(field),
                    evidence=evidence,
                )
            )
    return findings


def _form_control_evidence(field, dom_ctx: Dict[str, Any], visibility: str) -> Dict[str, Any]:
    outer = str(field)[:500]
    placeholder = (field.get("placeholder") or "").strip() or None
    placeholder_only = bool(placeholder)
    return {
        "detector": "accessibility_analyzer._check_form_controls",
        "tag_name": field.name,
        "input_type": (field.get("type") or "").lower() or None,
        "accessible_name": field.get("aria-label") or field.get("title"),
        "aria_label": field.get("aria-label"),
        "aria_labelledby": field.get("aria-labelledby"),
        "placeholder": placeholder,
        "placeholder_only": placeholder_only,
        "label_gap": "placeholder_only" if placeholder_only else "missing_label",
        "report_note": (
            "Placeholder text is not treated as an accessible label."
            if placeholder_only else None
        ),
        "name": field.get("name"),
        "element_text": field.get_text(strip=True)[:120] or None,
        "visibility_state": visibility,
        "location_hint": _location_hint(dom_ctx, field),
        "html": outer[:300],
        "outer_html": outer,
        "dom_context": dom_ctx,
    }


def _field_visibility_state(field) -> str:
    if field.get("aria-hidden") == "true":
        return "hidden"
    if field.get("hidden") is not None:
        return "hidden"
    if field.get("tabindex") == "-1" and not field.get("placeholder"):
        pass
    style = field.get("style") or ""
    if _HIDDEN_STYLE_RE.search(style):
        return "hidden"
    classes = " ".join(field.get("class") or []).lower()
    if any(marker in classes for marker in _HIDDEN_CLASS_MARKERS):
        return "hidden"
    for parent in field.parents:
        if getattr(parent, "name", None) in ("html", "[document]", None):
            break
        p_style = parent.get("style") or ""
        if _HIDDEN_STYLE_RE.search(p_style):
            return "hidden"
        p_classes = " ".join(parent.get("class") or []).lower()
        if any(marker in p_classes for marker in _HIDDEN_CLASS_MARKERS):
            return "hidden"
    w_attr = field.get("width") or field.get("size")
    if w_attr is not None:
        try:
            if int(str(w_attr).replace("px", "")) <= 1:
                return "inactive"
        except ValueError:
            pass
    return "visible"


def _control_hint_blob(dom_ctx: Dict[str, Any], field) -> str:
    parents = " ".join(dom_ctx.get("parent_hierarchy") or []).lower()
    el_id = (field.get("id") or "").lower()
    name = (field.get("name") or "").lower()
    classes = " ".join(field.get("class") or []).lower()
    return f"{parents} {el_id} {name} {classes}"


def _is_third_party_hidden_form_control(field, dom_ctx: Dict[str, Any], visibility: str) -> bool:
    if visibility not in ("hidden", "inactive"):
        return False
    blob = _control_hint_blob(dom_ctx, field)
    return any(marker in blob for marker in _THIRD_PARTY_HIDDEN_CONTROL_MARKERS)


def _location_hint(dom_ctx: Dict[str, Any], field) -> str:
    blob = _control_hint_blob(dom_ctx, field)
    if "search" in blob:
        return "search input"
    if any(x in blob for x in ("chat", "widget", "intercom", "zendesk", "messenger", "livechat")):
        return "chat widget input"
    if any(x in blob for x in ("header", "navbar", "nav", "topbar")):
        return "header input"
    if any(x in blob for x in ("footer", "subscribe", "newsletter")):
        return "footer/newsletter input"
    if field.name == "textarea":
        return "textarea"
    return f"{field.name} control"


def _check_links_buttons(soup, page_url: str) -> List[Finding]:
    findings: List[Finding] = []
    for el in soup.find_all(["a", "button"]):
        text = el.get_text(strip=True)
        accessible = (
            text
            or el.get("aria-label")
            or el.get("title")
            or (el.find("img") and el.find("img").get("alt"))
        )
        if not accessible:
            findings.append(
                Finding(
                    type=FindingType.ACCESSIBILITY,
                    severity=Severity.MEDIUM,
                    title=f"{el.name.title()} without accessible name",
                    description=f"A <{el.name}> has no text or aria-label.",
                    recommendation="Provide visible text or an aria-label.",
                    page_url=page_url,
                    selector=_selector_for(el),
                )
            )
    return findings


def _check_document(soup, page_url: str) -> List[Finding]:
    findings: List[Finding] = []
    html_tag = soup.find("html")
    if html_tag is not None and not html_tag.get("lang"):
        findings.append(
            Finding(
                type=FindingType.ACCESSIBILITY,
                severity=Severity.MEDIUM,
                title="Missing document language",
                description="The <html> element has no lang attribute.",
                recommendation='Set the page language, e.g. <html lang="en">.',
                page_url=page_url,
            )
        )
    if soup.find("title") is None and soup.find("head") is not None:
        findings.append(
            Finding(
                type=FindingType.ACCESSIBILITY,
                severity=Severity.MEDIUM,
                title="Missing document title",
                description="The page has no <title> element.",
                recommendation="Add a descriptive <title> to the document head.",
                page_url=page_url,
            )
        )
    return findings


def _check_duplicate_ids(soup, page_url: str) -> List[Finding]:
    seen: Dict[str, int] = {}
    for el in soup.find_all(id=True):
        seen[el["id"]] = seen.get(el["id"], 0) + 1
    findings: List[Finding] = []
    for el_id, count in seen.items():
        if count > 1:
            findings.append(
                Finding(
                    type=FindingType.ACCESSIBILITY,
                    severity=Severity.LOW,
                    title="Duplicate element id",
                    description=f'id="{el_id}" appears {count} times; ids must be unique.',
                    recommendation="Ensure every id attribute is unique within the document.",
                    page_url=page_url,
                    evidence={"id": el_id, "count": count, "developer_appendix": True},
                )
            )
    return findings


def _is_decorative(img) -> bool:
    role = (img.get("role") or "").lower()
    return role == "presentation" or role == "none" or img.get("aria-hidden") == "true"


def _selector_for(el) -> str:
    if el.get("id"):
        return f"{el.name}#{el['id']}"
    classes = el.get("class")
    if classes:
        return f"{el.name}.{'.'.join(classes[:2])}"
    return el.name
