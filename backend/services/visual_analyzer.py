"""Visual / layout analysis.

The heavy lifting runs *inside the browser* via a single injected JavaScript
probe (:data:`LAYOUT_PROBE_JS`) which returns a structured snapshot of layout
metrics. Pure-Python functions then turn those metrics into findings, applying
the thresholds from :mod:`backend.config`.

Splitting "measure in the browser" from "interpret in Python" keeps the
interpretation layer deterministic and unit-testable without a browser.
"""

from __future__ import annotations

from typing import Any, Dict, List

from ..config import QC_CONFIG, THRESHOLDS, Thresholds
from ..logging_config import get_logger
from ..models import Finding, FindingType, Severity
from .finding_normalizer import is_false_positive_overlap
from .spatial_suppression import SpatialSuppressor

logger = get_logger(__name__)


# JavaScript executed in the page to collect layout metrics. It is intentionally
# self-contained and returns a JSON-serialisable object.
LAYOUT_PROBE_JS = r"""
() => {
  const doc = document.documentElement;
  const viewportWidth = window.innerWidth;
  const viewportHeight = window.innerHeight;

  const describe = (el) => {
    if (!el || !el.tagName) return 'unknown';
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

  // --- horizontal overflow --------------------------------------------- //
  const overflowElements = [];
  const all = Array.from(document.body ? document.body.querySelectorAll('*') : []);
  for (const el of all) {
    if (!isVisible(el)) continue;
    const r = el.getBoundingClientRect();
    if (r.right > viewportWidth + 1 || r.left < -1) {
      overflowElements.push({
        selector: describe(el),
        x: Math.round(r.left),
        y: Math.round(r.top + window.scrollY),
        height: Math.round(r.height),
        right: Math.round(r.right),
        left: Math.round(r.left),
        width: Math.round(r.width),
        top: Math.round(r.top + window.scrollY),
        bottom: Math.round(r.bottom + window.scrollY),
      });
    }
    if (overflowElements.length >= 15) break;
  }

  // --- candidate content blocks (for gaps & overlaps) ------------------ //
  // Only blocks that actually contain visible content count: empty spacer
  // elements are intentionally excluded so the space they occupy is detected
  // as an "excessive vertical gap" between real content sections.
  const hasContent = (el) => {
    if (el.textContent && el.textContent.trim().length > 0) return true;
    return el.querySelector('img, svg, video, canvas, picture, input, button, iframe, select, textarea') !== null;
  };
  const blockSelectors = 'body > *, main > *, section, header, footer, article, .container > *';
  const seen = new Set();
  let blocks = [];
  document.querySelectorAll(blockSelectors).forEach((el) => {
    if (seen.has(el) || !isVisible(el)) return;
    seen.add(el);
    const r = el.getBoundingClientRect();
    const top = r.top + window.scrollY;
    const bottom = r.bottom + window.scrollY;
    if (r.height < 8) return; // skip slivers
    if (!hasContent(el)) return; // skip empty spacer blocks
    blocks.push({ selector: describe(el), el: el, top: Math.round(top), bottom: Math.round(bottom),
                  left: Math.round(r.left), right: Math.round(r.right), height: Math.round(r.height) });
  });
  blocks.sort((a, b) => a.top - b.top);

  // Drop wrapper blocks that contain other blocks so gaps between real
  // sections (e.g. contact intro -> form) are measured, not swallowed by
  // app-shell / container parents.
  const contentBlocks = blocks.filter((a) =>
    !blocks.some((b) => b !== a && a.el.contains(b.el))
  );
  contentBlocks.sort((a, b) => a.top - b.top);

  // --- vertical gaps between consecutive visible content blocks -------- //
  const verticalGaps = [];
  for (let i = 0; i < contentBlocks.length - 1; i++) {
    const prev = contentBlocks[i];
    const next = contentBlocks[i + 1];
    const gap = next.top - prev.bottom;
    if (gap > 0) {
      verticalGaps.push({
        gap: Math.round(gap),
        gap_px: Math.round(gap),
        previous_selector: prev.selector,
        next_selector: next.selector,
        afterSelector: prev.selector,
        beforeSelector: next.selector,
        at: prev.bottom,
        left: Math.min(prev.left, next.left),
        right: Math.max(prev.right, next.right),
        top: prev.bottom,
        bottom: next.top,
        x: Math.min(prev.left, next.left),
        y: prev.bottom,
        width: Math.max(1, Math.max(prev.right, next.right) - Math.min(prev.left, next.left)),
        height: Math.max(1, next.top - prev.bottom),
      });
    }
  }

  // --- overlap detection (siblings / peers only, not ancestor-descendant) --- //
  const isGenericWrapper = (sel) => {
    if (!sel) return true;
    return /^(body|html|main|div#root|#root)(\\.|$)/.test(sel)
      || sel.includes('.app-shell')
      || sel.includes('.container');
  };
  const overlaps = [];
  for (let i = 0; i < blocks.length && overlaps.length < 10; i++) {
    for (let j = i + 1; j < blocks.length; j++) {
      const a = blocks[i], b = blocks[j];
      if (a.el.contains(b.el) || b.el.contains(a.el)) continue;
      const selA = a.selector, selB = b.selector;
      if (isGenericWrapper(selA) || isGenericWrapper(selB)) continue;
      const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
      if (oy > 4 && ox > 4 && (ox * oy) >= 100) {
        const left = Math.max(a.left, b.left);
        const top = Math.max(a.top, b.top);
        const right = Math.min(a.right, b.right);
        const bottom = Math.min(a.bottom, b.bottom);
        overlaps.push({
          a: selA, b: selB, overlapX: ox, overlapY: oy,
          left, top, right, bottom,
          x: left, y: top, width: Math.max(1, right - left), height: Math.max(1, bottom - top),
        });
        break;
      }
    }
  }

  // --- text clipping (overflow hidden + scroll overflow) ---------------- //
  const clippedText = [];
  const textSelectors = 'p, blockquote, h1, h2, h3, h4, h5, h6, li, span, div, article';
  for (const el of document.querySelectorAll(textSelectors)) {
    if (!isVisible(el)) continue;
    const text = (el.textContent || '').trim();
    if (text.length < 40) continue;
    const style = window.getComputedStyle(el);
    const overflowY = style.overflowY || style.overflow;
    if (!['hidden', 'clip'].includes(overflowY)) continue;
    const clientH = el.clientHeight;
    const scrollH = el.scrollHeight;
    if (clientH <= 0 || scrollH - clientH < 8) continue;
    if (el.closest('[aria-hidden="true"]')) continue;
    clippedText.push({
      selector: describe(el),
      clientHeight: clientH,
      scrollHeight: scrollH,
      overflow: overflowY,
      textLength: text.length,
      x: Math.round(el.getBoundingClientRect().left),
      y: Math.round(el.getBoundingClientRect().top + window.scrollY),
      width: Math.round(el.getBoundingClientRect().width),
      height: Math.round(el.getBoundingClientRect().height),
      left: Math.round(el.getBoundingClientRect().left),
      right: Math.round(el.getBoundingClientRect().right),
      top: Math.round(el.getBoundingClientRect().top + window.scrollY),
      bottom: Math.round(el.getBoundingClientRect().bottom + window.scrollY),
    });
    if (clippedText.length >= 10) break;
  }

  const hiddenContent = [];
  for (const el of document.querySelectorAll(textSelectors)) {
    const text = (el.textContent || '').trim();
    if (text.length < 60) continue;
    const style = window.getComputedStyle(el);
    const hidden = style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity || '1') === 0;
    if (!hidden) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 40 || r.height < 20) continue;
    hiddenContent.push({
      selector: describe(el),
      reason: style.display === 'none' ? 'display:none' : (style.visibility === 'hidden' ? 'visibility:hidden' : 'opacity:0'),
      x: Math.round(r.left),
      y: Math.round(r.top + window.scrollY),
      width: Math.round(r.width),
      height: Math.round(r.height),
      left: Math.round(r.left),
      right: Math.round(r.right),
      top: Math.round(r.top + window.scrollY),
      bottom: Math.round(r.bottom + window.scrollY),
    });
    if (hiddenContent.length >= 10) break;
  }

  return {
    viewportWidth, viewportHeight,
    scrollWidth: doc.scrollWidth, scrollHeight: doc.scrollHeight,
    overflowElements, verticalGaps, overlaps, clippedText, hiddenContent,
    blockCount: contentBlocks.length,
  };
}
"""


def analyze_layout_metrics(
    metrics: Dict[str, Any],
    page_url: str,
    viewport: str,
    thresholds: Thresholds = THRESHOLDS,
    suppressor: SpatialSuppressor | None = None,
) -> List[Finding]:
    """Turn a layout-metrics snapshot into findings.

    Args:
        metrics: Output of :data:`LAYOUT_PROBE_JS`.
        page_url: URL of the analysed page.
        viewport: Viewport label the metrics were captured at.
        thresholds: Tunable thresholds.
    """
    findings: List[Finding] = []
    if not metrics:
        return findings

    active_suppressor = suppressor or SpatialSuppressor(
        QC_CONFIG.spatial_suppression_radius_px,
        QC_CONFIG.max_findings_per_type_per_page,
    )
    findings.extend(_horizontal_overflow(metrics, page_url, viewport, thresholds, active_suppressor))
    findings.extend(_vertical_gaps(metrics, page_url, viewport, thresholds, active_suppressor))
    findings.extend(_overlaps(metrics, page_url, viewport, active_suppressor))
    findings.extend(_text_clipping(metrics, page_url, viewport, active_suppressor))
    return findings


def _vertical_gaps(
    metrics: Dict[str, Any],
    page_url: str,
    viewport: str,
    thresholds: Thresholds,
    suppressor: SpatialSuppressor,
) -> List[Finding]:
    """Vertical gap detection — demoted to visual suggestion by default."""
    findings: List[Finding] = []
    candidates = [
        gap
        for gap in metrics.get("verticalGaps", [])
        if gap.get("gap", 0) > thresholds.max_vertical_gap_px
    ]
    if not candidates:
        return findings

    gap = max(candidates, key=lambda g: g.get("gap", 0))
    size = gap.get("gap", 0)
    prev_sel = gap.get("previous_selector") or gap.get("afterSelector", "")
    next_sel = gap.get("next_selector") or gap.get("beforeSelector", "")

    bbox = _bbox_from_record(gap)
    if not QC_CONFIG.enable_subjective_layout:
        # Store as optional visual suggestion — not an objective defect
        if QC_CONFIG.enable_visual_suggestions:
            if not suppressor.admit("duplicate_visual_defects", bbox):
                return findings
            findings.append(
                Finding(
                    type=FindingType.VISUAL_SUGGESTION,
                    severity=Severity.LOW,
                    title="Excessive Vertical Gap",
                    description=(
                        f"Detected {size}px vertical gap between "
                        f"'{prev_sel}' and '{next_sel}'. Needs design review."
                    ),
                    recommendation="Review spacing with design team — not a functional defect.",
                    page_url=page_url,
                    viewport=viewport,
                    selector=next_sel or None,
                    evidence={
                        "previous_selector": prev_sel,
                        "next_selector": next_sel,
                        "gap_px": size,
                        "visual_suggestion": True,
                        **gap,
                    },
                    qc_priority="P2",
                )
            )
        return findings

    if not suppressor.admit("duplicate_visual_defects", bbox):
        return findings
    findings.append(
        # Optional mode only; still suppress duplicate visual clusters.
        Finding(
            type=FindingType.LAYOUT,
            severity=Severity.LOW,
            title="Excessive Vertical Gap",
            description=(
                f"Detected {size}px vertical gap between "
                f"'{prev_sel}' and '{next_sel}'."
            ),
            recommendation="Reduce excess vertical spacing/margins between sections.",
            page_url=page_url,
            viewport=viewport,
            selector=next_sel or None,
            evidence={
                "previous_selector": prev_sel,
                "next_selector": next_sel,
                "gap_px": size,
                **gap,
            },
            qc_priority="P2",
        )
    )
    return findings


def _horizontal_overflow(
    metrics: Dict[str, Any],
    page_url: str,
    viewport: str,
    thresholds: Thresholds,
    suppressor: SpatialSuppressor,
) -> List[Finding]:
    findings: List[Finding] = []
    viewport_width = _safe_int(metrics.get("viewportWidth"))
    scroll_width = _safe_int(metrics.get("scrollWidth"))

    if not _valid_viewport_metrics(viewport_width, scroll_width):
        return findings

    overflow_px = scroll_width - viewport_width
    horizontal_scroll_required = overflow_px > 20

    if horizontal_scroll_required:
        if suppressor.admit(
            "overflow",
            {"x": 0, "y": 0, "width": viewport_width, "height": max(1, _safe_int(metrics.get("viewportHeight")) or 1)},
        ):
            is_mobile = viewport in ("mobile", "tablet")
            severity = Severity.MEDIUM if is_mobile else Severity.HIGH
            confidence = "needs_review" if is_mobile else "certain"
            findings.append(
                Finding(
                    type=FindingType.LAYOUT,
                    severity=severity,
                    title="Horizontal overflow on page",
                    description=(
                        f"Page content is {scroll_width}px wide but the viewport is "
                        f"{viewport_width}px (+{overflow_px}px horizontal scroll required)."
                    ),
                    recommendation="Constrain widths with max-width:100% / overflow-x rules.",
                    page_url=page_url,
                    viewport=viewport,
                    confidence_level=confidence,
                    evidence={
                        "scroll_width": scroll_width,
                        "viewport_width": viewport_width,
                        "overflow_px": overflow_px,
                        "horizontal_scroll_required": True,
                        "suspected_issue": is_mobile,
                    },
                    qc_priority="P0",
                )
            )

    for el in metrics.get("overflowElements", [])[:5]:
        if not _element_overflow_reportable(el, viewport_width):
            continue
        if not suppressor.admit("overflow", _bbox_from_record(el)):
            continue
        el_overflow = max(0, _safe_int(el.get("right")) - viewport_width)
        is_mobile = viewport in ("mobile", "tablet")
        findings.append(
            Finding(
                type=FindingType.RESPONSIVE,
                severity=Severity.MEDIUM if is_mobile else Severity.HIGH,
                title="Element extends beyond viewport",
                description=(
                    f"Element '{el.get('selector')}' extends to {el.get('right')}px "
                    f"(viewport {viewport_width}px, +{el_overflow}px)."
                ),
                recommendation="Review fixed widths/margins on this element for the breakpoint.",
                page_url=page_url,
                viewport=viewport,
                selector=el.get("selector"),
                confidence_level="needs_review" if is_mobile else "likely",
                evidence={
                    **el,
                    "viewport_width": viewport_width,
                    "overflow_px": el_overflow,
                    "element_visible": True,
                    "horizontal_scroll_required": el_overflow > 20,
                    "suspected_issue": is_mobile,
                },
                qc_priority="P0",
            )
        )
    return findings


def _safe_int(value) -> int:
    try:
        if value is None:
            return 0
        return int(value)
    except (TypeError, ValueError):
        return 0


def _valid_viewport_metrics(viewport_width: int, scroll_width: int) -> bool:
    return viewport_width > 0 and scroll_width > 0


def _element_overflow_reportable(el: Dict[str, Any], viewport_width: int) -> bool:
    if not _valid_viewport_metrics(viewport_width, _safe_int(el.get("right")) or viewport_width + 1):
        return False
    overflow_px = max(0, _safe_int(el.get("right")) - viewport_width)
    if overflow_px <= 20:
        return False
    width = _safe_int(el.get("width"))
    height = _safe_int(el.get("height"))
    if width <= 0 or height <= 0:
        return False
    return True


def _text_clipping(
    metrics: Dict[str, Any],
    page_url: str,
    viewport: str,
    suppressor: SpatialSuppressor,
) -> List[Finding]:
    findings: List[Finding] = []
    for clip in metrics.get("clippedText", [])[:5]:
        client_h = clip.get("clientHeight", 0)
        scroll_h = clip.get("scrollHeight", 0)
        overflow_px = scroll_h - client_h
        if overflow_px < 8:
            continue
        if clip.get("textLength", 0) < 40:
            continue
        if not suppressor.admit("clipped_text", _bbox_from_record(clip)):
            continue
        findings.append(
            Finding(
                type=FindingType.RESPONSIVE,
                severity=Severity.MEDIUM,
                title="Text content may be clipped",
                description=(
                    f"Element '{clip.get('selector')}' hides {overflow_px}px of text "
                    f"(clientHeight {client_h}px, scrollHeight {scroll_h}px)."
                ),
                recommendation="Remove fixed heights or change overflow so text remains readable.",
                page_url=page_url,
                viewport=viewport,
                selector=clip.get("selector"),
                evidence=clip,
            )
        )
    return findings


def _overlaps(
    metrics: Dict[str, Any],
    page_url: str,
    viewport: str,
    suppressor: SpatialSuppressor,
) -> List[Finding]:
    findings: List[Finding] = []
    for ov in metrics.get("overlaps", [])[:5]:
        a_sel = ov.get("a", "")
        b_sel = ov.get("b", "")
        if is_false_positive_overlap(a_sel, b_sel, ov):
            continue
        # Subjective overlap — skip unless blocking interaction (not detectable here)
        if not QC_CONFIG.enable_subjective_layout:
            continue
        if not suppressor.admit("layout_overlap", _bbox_from_record(ov)):
            continue
        findings.append(
            Finding(
                type=FindingType.RESPONSIVE,
                severity=Severity.MEDIUM,
                title="Overlapping content blocks",
                description=(
                    f"Blocks '{a_sel}' and '{b_sel}' overlap "
                    f"({ov.get('overlapX')}x{ov.get('overlapY')}px)."
                ),
                recommendation="Check positioning/negative margins causing the overlap.",
                page_url=page_url,
                viewport=viewport,
                evidence=ov,
            )
        )
    return findings


def _bbox_from_record(record: Dict[str, Any]) -> Dict[str, Any] | None:
    if {"x", "y", "width", "height"}.issubset(record.keys()):
        if (record.get("width") or 0) > 0 and (record.get("height") or 0) > 0:
            return {
                "x": record.get("x", 0),
                "y": record.get("y", 0),
                "width": record.get("width", 0),
                "height": record.get("height", 0),
            }
    if {"left", "top", "right", "bottom"}.issubset(record.keys()):
        w = (record.get("right", 0) or 0) - (record.get("left", 0) or 0)
        h = (record.get("bottom", 0) or 0) - (record.get("top", 0) or 0)
        if w > 0 and h > 0:
            return {
                "x": record.get("left", 0),
                "y": record.get("top", 0),
                "width": w,
                "height": h,
            }
    return None
