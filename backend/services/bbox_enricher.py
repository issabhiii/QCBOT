"""Attach bounding boxes to findings for screenshot highlight overlays."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..models import Finding, PageCapture

BBOX_COLLECT_JS = r"""
(selectors) => {
  const describe = (el) => {
    if (!el || !el.tagName) return null;
    let sel = el.tagName.toLowerCase();
    if (el.id) sel += '#' + el.id;
    else if (el.className && typeof el.className === 'string') {
      const cls = el.className.trim().split(/\s+/).slice(0, 2).join('.');
      if (cls) sel += '.' + cls;
    }
    return sel;
  };

  const isVisible = (el) => {
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity) === 0)
      return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };

  const boxes = {};
  const seen = new Set();

  const trySelector = (sel) => {
    if (!sel || seen.has(sel)) return;
    seen.add(sel);
    try {
      const el = document.querySelector(sel);
      if (!el || !isVisible(el)) return;
      const r = el.getBoundingClientRect();
      boxes[sel] = {
        x: Math.round(r.left + window.scrollX),
        y: Math.round(r.top + window.scrollY),
        width: Math.round(r.width),
        height: Math.round(r.height),
      };
    } catch (e) { /* ignore invalid selectors */ }
  };

  for (const sel of selectors) trySelector(sel);

  // Also index visible elements by described selector for fuzzy match
  const all = document.querySelectorAll('img, input, button, a, blockquote, p, div, span, form, section');
  for (const el of all) {
    if (!isVisible(el)) continue;
    const sel = describe(el);
    if (sel && !boxes[sel]) {
      const r = el.getBoundingClientRect();
      boxes[sel] = {
        x: Math.round(r.left + window.scrollX),
        y: Math.round(r.top + window.scrollY),
        width: Math.round(r.width),
        height: Math.round(r.height),
      };
    }
  }
  return boxes;
}
"""


def collect_element_boxes(page, selectors: List[str]) -> Dict[str, Dict[str, int]]:
    """Collect bounding boxes for selectors in the live page."""
    if not selectors:
        return {}
    try:
        return page.evaluate(BBOX_COLLECT_JS, selectors) or {}
    except Exception:  # noqa: BLE001
        return {}


def gap_bounding_box(
    evidence: Dict[str, Any],
    viewport_width: int,
) -> Optional[Dict[str, int]]:
    """Build a highlight region for excessive vertical gaps."""
    gap_px = evidence.get("gap_px") or evidence.get("gap")
    at_y = evidence.get("at")
    if gap_px is None or at_y is None:
        return None
    return {
        "x": 0,
        "y": int(at_y),
        "width": int(viewport_width or 1440),
        "height": int(gap_px),
    }


def enrich_findings_with_bboxes(
    findings: List[Finding],
    pages: List[PageCapture],
) -> None:
    """Mutate findings in-place with bounding_box in evidence when possible."""
    page_index: Dict[str, PageCapture] = {p.url.rstrip("/") or p.url: p for p in pages}
    # Also index without trailing slash normalization
    for p in pages:
        page_index.setdefault(p.url, p)

    for finding in findings:
        if finding.evidence.get("bounding_box"):
            continue

        page = _find_page(page_index, finding.page_url)
        if not page:
            continue

        viewport_name = finding.viewport or (finding.affected_viewports[0] if finding.affected_viewports else None)
        vp_capture = _find_viewport(page, viewport_name)
        if not vp_capture:
            vp_capture = page.viewports[0] if page.viewports else None
        if not vp_capture:
            continue

        boxes = (vp_capture.layout_metrics or {}).get("elementBoxes", {})
        selector = finding.selector or ""

        if finding.title == "Excessive Vertical Gap":
            bbox = gap_bounding_box(
                finding.evidence,
                vp_capture.layout_metrics.get("viewportWidth", vp_capture.width),
            )
            if bbox:
                finding.evidence["bounding_box"] = bbox
            continue

        if selector and selector in boxes:
            finding.evidence["bounding_box"] = boxes[selector]
            finding.evidence["screenshot_viewport"] = vp_capture.viewport
            finding.evidence["screenshot_page_url"] = page.url
            continue

        # Fuzzy: partial class match
        for key, box in boxes.items():
            if selector and (key in selector or selector in key):
                finding.evidence["bounding_box"] = box
                finding.evidence["screenshot_viewport"] = vp_capture.viewport
                finding.evidence["screenshot_page_url"] = page.url
                break


def _find_page(index: Dict[str, PageCapture], url: Optional[str]) -> Optional[PageCapture]:
    if not url:
        return None
    if url in index:
        return index[url]
    stripped = url.rstrip("/")
    if stripped in index:
        return index[stripped]
    for key, page in index.items():
        if key.rstrip("/") == stripped:
            return page
    return None


def _find_viewport(page: PageCapture, viewport: Optional[str]):
    if not viewport:
        return None
    for vp in page.viewports:
        if vp.viewport == viewport:
            return vp
    return None
