"""Detect non-functional interactive elements via safe click probing.

Modern SPAs update DOM state without navigation or network calls. A control is
considered functional when any meaningful before/after state change is observed.
"""

from __future__ import annotations

import hashlib
from typing import Any, Dict, List, Optional, Tuple

from ..logging_config import get_logger

logger = get_logger(__name__)

_COLLECT_CANDIDATES_JS = r"""
() => {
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
    if (!el || !el.getBoundingClientRect) return false;
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity) === 0)
      return false;
    if (el.getAttribute('aria-hidden') === 'true') return false;
    const r = el.getBoundingClientRect();
    return r.width > 2 && r.height > 2;
  };

  const isDisabled = (el) => el.disabled || el.getAttribute('aria-disabled') === 'true';

  const detectPattern = (el) => {
    const role = (el.getAttribute('role') || '').toLowerCase();
    if (role === 'tab' || el.closest('[role="tablist"]')) return 'tab';
    if (role === 'switch' || el.getAttribute('aria-pressed') !== null) return 'toggle';
    if (el.tagName === 'SUMMARY' || el.getAttribute('aria-expanded') !== null) return 'accordion';
    const cls = `${el.className || ''} ${el.getAttribute('aria-label') || ''}`.toLowerCase();
    if (el.closest('[class*="carousel"], [class*="slider"], [class*="swiper"], [data-carousel]'))
      return 'carousel';
    if (/\b(prev|next|arrow|slide)\b/.test(cls) && el.closest('[class*="carousel"], [class*="slider"]'))
      return 'carousel';
    if (el.getAttribute('aria-haspopup') || el.getAttribute('aria-controls')) return 'dropdown';
    if (/\b(filter|sort|facet)\b/.test(cls)) return 'filter';
    return 'generic';
  };

  const seen = new Set();
  const selectors = [
    'button:not([disabled])',
    '[role="button"]:not([aria-disabled="true"])',
    '[role="tab"]:not([aria-disabled="true"])',
    'summary',
    '[role="switch"]:not([aria-disabled="true"])',
    'input[type="checkbox"]:not([disabled])',
    'input[type="radio"]:not([disabled])',
  ];
  const out = [];
  for (const sel of selectors) {
    for (const el of document.querySelectorAll(sel)) {
      if (seen.has(el)) continue;
      seen.add(el);
      if (el.tagName === 'A' || el.closest('a[href]')) continue;
      const form = el.closest('form');
      const inputType = (el.getAttribute('type') || el.type || '').toLowerCase();
      if (form && inputType === 'submit') continue;
      if (!isVisible(el) || isDisabled(el)) continue;
      out.push({
        index: out.length,
        selector: describe(el),
        text: (el.textContent || el.getAttribute('aria-label') || '').trim().slice(0, 120),
        pattern: detectPattern(el),
        role: el.getAttribute('role') || el.tagName.toLowerCase(),
      });
    }
  }
  return out;
}
"""

_CAPTURE_STATE_JS = r"""
(index) => {
  const hashStr = (value) => {
    const s = String(value ?? '');
    let h = 5381;
    for (let i = 0; i < s.length; i++) h = ((h << 5) + h) ^ s.charCodeAt(i);
    return (h >>> 0).toString(16);
  };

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
    if (!el || !el.getBoundingClientRect) return false;
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity) === 0)
      return false;
    const r = el.getBoundingClientRect();
    return r.width > 2 && r.height > 2;
  };

  const getCandidateNodes = () => {
    const seen = new Set();
    const nodes = [];
    const selectors = [
      'button:not([disabled])',
      '[role="button"]:not([aria-disabled="true"])',
      '[role="tab"]:not([aria-disabled="true"])',
      'summary',
      '[role="switch"]:not([aria-disabled="true"])',
      'input[type="checkbox"]:not([disabled])',
      'input[type="radio"]:not([disabled])',
    ];
    for (const sel of selectors) {
      for (const node of document.querySelectorAll(sel)) {
        if (seen.has(node)) continue;
        seen.add(node);
        if (node.tagName === 'A' || node.closest('a[href]')) continue;
        const form = node.closest('form');
        const inputType = (node.getAttribute('type') || node.type || '').toLowerCase();
        if (form && inputType === 'submit') continue;
        if (!isVisible(node) || node.disabled || node.getAttribute('aria-disabled') === 'true') continue;
        nodes.push(node);
      }
    }
    return nodes;
  };

  const visibleMainText = () => {
    const root =
      document.querySelector('main, [role="main"], #root, #app, [data-testid="root"]') ||
      document.body;
    return (root.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 12000);
  };

  const domFingerprint = () => {
    const parts = [];
    const root =
      document.querySelector('main, [role="main"], #root, #app') || document.body;
    parts.push(root ? root.innerHTML.length : 0);
    parts.push(document.querySelectorAll('[role="tabpanel"], [data-tab-panel], .tab-panel').length);
    parts.push(
      Array.from(document.querySelectorAll('[role="tab"][aria-selected="true"]'))
        .map((el) => (el.textContent || '').trim())
        .join('|'),
    );
    parts.push(
      Array.from(document.querySelectorAll('[aria-expanded="true"]'))
        .map((el) => describe(el))
        .join('|'),
    );
    parts.push(document.querySelectorAll('details[open]').length);
    parts.push(
      Array.from(document.querySelectorAll('[role="dialog"], dialog[open], .modal:not([hidden])'))
        .filter(isVisible)
        .length,
    );
    parts.push(
      Array.from(document.querySelectorAll('[role="menu"], [role="listbox"], .dropdown-menu'))
        .filter(isVisible)
        .length,
    );
    return hashStr(parts.join('::'));
  };

  const elementState = (el) => {
    if (!el) return null;
    const parent = el.parentElement;
    const container =
      el.closest(
        '[role="tablist"], [role="tabpanel"], .carousel, [class*="carousel"], [class*="slider"], [role="dialog"], nav, section, form',
      ) || parent;
    const panelId = el.getAttribute('aria-controls');
    let tabPanelText = '';
    if (panelId) {
      const panel = document.getElementById(panelId);
      if (panel) tabPanelText = (panel.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 2000);
    } else if (el.getAttribute('role') === 'tab') {
      const list = el.closest('[role="tablist"]');
      const panels = list
        ? Array.from(list.parentElement?.querySelectorAll('[role="tabpanel"]') || [])
        : [];
      tabPanelText = panels.map((p) => (p.innerText || '').slice(0, 400)).join('|');
    }
    const imgs = container
      ? Array.from(container.querySelectorAll('img')).filter(isVisible).map((img) => img.currentSrc || img.src)
      : [];
    return {
      ariaSelected: el.getAttribute('aria-selected'),
      ariaExpanded: el.getAttribute('aria-expanded'),
      ariaPressed: el.getAttribute('aria-pressed'),
      checked: !!el.checked,
      selected: !!el.selected,
      className: typeof el.className === 'string' ? el.className : '',
      parentClassName: parent && typeof parent.className === 'string' ? parent.className : '',
      containerClassName: container && typeof container.className === 'string' ? container.className : '',
      nearbyCards: container
        ? container.querySelectorAll('article, .card, [class*="card"], li, [role="listitem"]').length
        : 0,
      visibleNearbyImages: imgs.join('|'),
      tabPanelTextHash: hashStr(tabPanelText),
      menuVisible: !!document.querySelector(
        '[role="menu"]:not([hidden]), [role="listbox"]:not([hidden]), .dropdown-menu:not([hidden])',
      ),
    };
  };

  const nodes = getCandidateNodes();
  const target = index >= 0 && index < nodes.length ? nodes[index] : null;
  const active = document.activeElement;

  return {
    url: location.href,
    title: document.title || '',
    visibleTextHash: hashStr(visibleMainText()),
    domFingerprint: domFingerprint(),
    dialogCount: document.querySelectorAll('[role="dialog"], dialog[open]').length,
    visibleModals: Array.from(document.querySelectorAll('[role="dialog"], dialog[open], .modal'))
      .filter(isVisible)
      .map((n) => describe(n))
      .join('|'),
    openDetails: document.querySelectorAll('details[open]').length,
    ariaExpandedGlobal: Array.from(document.querySelectorAll('[aria-expanded]'))
      .map((n) => `${describe(n)}=${n.getAttribute('aria-expanded')}`)
      .join('|'),
    ariaSelectedGlobal: Array.from(document.querySelectorAll('[aria-selected]'))
      .map((n) => `${describe(n)}=${n.getAttribute('aria-selected')}`)
      .join('|'),
    activeElement: active ? describe(active) : '',
    menuVisible: !!document.querySelector(
      '[role="menu"]:not([hidden]), [role="listbox"]:not([hidden]), .dropdown-menu:not([hidden])',
    ),
    element: elementState(target),
  };
}
"""

_CLICK_CANDIDATE_JS = r"""
(index) => {
  const isVisible = (el) => {
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden') return false;
    const r = el.getBoundingClientRect();
    return r.width > 2 && r.height > 2;
  };

  const describe = (el) => {
    let sel = el.tagName.toLowerCase();
    if (el.id) sel += '#' + el.id;
    else if (el.className && typeof el.className === 'string') {
      const cls = el.className.trim().split(/\s+/).slice(0, 2).join('.');
      if (cls) sel += '.' + cls;
    }
    return sel;
  };

  const seen = new Set();
  const nodes = [];
  const selectors = [
    'button:not([disabled])',
    '[role="button"]:not([aria-disabled="true"])',
    '[role="tab"]:not([aria-disabled="true"])',
    'summary',
    '[role="switch"]:not([aria-disabled="true"])',
    'input[type="checkbox"]:not([disabled])',
    'input[type="radio"]:not([disabled])',
  ];
  for (const sel of selectors) {
    for (const node of document.querySelectorAll(sel)) {
      if (seen.has(node)) continue;
      seen.add(node);
      if (node.tagName === 'A' || node.closest('a[href]')) continue;
      const form = node.closest('form');
      const inputType = (node.getAttribute('type') || node.type || '').toLowerCase();
      if (form && inputType === 'submit') continue;
      if (!isVisible(node) || node.disabled || node.getAttribute('aria-disabled') === 'true') continue;
      nodes.push(node);
    }
  }
  if (index < 0 || index >= nodes.length) return { ok: false, reason: 'index_out_of_range' };
  const el = nodes[index];
  el.scrollIntoView({ block: 'center', inline: 'center' });
  el.click();
  return { ok: true, selector: describe(el) };
}
"""


def probe_non_functional_buttons(page, page_url: str, settle_ms: int = 750) -> List[Dict[str, Any]]:
    """Click visible interactive elements; report only confirmed dead controls."""
    issues: List[Dict[str, Any]] = []
    try:
        candidates = page.evaluate(_COLLECT_CANDIDATES_JS) or []
    except Exception as exc:  # noqa: BLE001
        logger.debug("Interaction candidate probe failed: %s", exc)
        return issues

    for candidate in candidates[:15]:
        index = candidate.get("index", 0)
        selector = candidate.get("selector")
        if not selector:
            continue
        text = candidate.get("text", "")
        pattern = candidate.get("pattern", "generic")
        from .event_bus import emit_scan_event

        emit_scan_event(
            "click_action",
            f"Clicking control: {text or selector}",
            {"selector": selector, "text": text, "pattern": pattern},
        )

        network_urls: List[str] = []

        def _on_request(request) -> None:
            network_urls.append(request.url)

        page.on("request", _on_request)
        try:
            before = page.evaluate(_CAPTURE_STATE_JS, index)
            crop_before = _element_crop_hash(page, selector)
            region_before = _region_visual_hash(page, selector)
            click_result = page.evaluate(_CLICK_CANDIDATE_JS, index)
            if not click_result.get("ok"):
                continue
            page.wait_for_timeout(settle_ms)
            after = page.evaluate(_CAPTURE_STATE_JS, index)
            crop_after = _element_crop_hash(page, selector)
            region_after = _region_visual_hash(page, selector)
        except Exception:  # noqa: BLE001
            continue
        finally:
            try:
                page.remove_listener("request", _on_request)
            except Exception:  # noqa: BLE001
                pass

        verdict, signals = classify_click_outcome(
            before,
            after,
            network_requests=len(network_urls),
            crop_hash_before=crop_before,
            crop_hash_after=crop_after,
            region_hash_before=region_before,
            region_hash_after=region_after,
            pattern=pattern,
        )

        if after.get("url") != page_url and after.get("url") != before.get("url"):
            try:
                page.goto(page_url, wait_until="load", timeout=15000)
                page.wait_for_timeout(200)
            except Exception:  # noqa: BLE001
                pass

        if verdict in ("functional", "uncertain"):
            emit_scan_event(
                "click_action",
                f"Control responded: {text or selector}",
                {"selector": selector, "signals": signals, "verdict": verdict},
            )
            continue

        issue = {
            "selector": selector,
            "text": text,
            "page_url": page_url,
            "pattern": pattern,
            "verdict": verdict,
            "confidence": "needs_review" if verdict == "uncertain" else "certain",
            "change_signals": signals,
            "network_requests": len(network_urls),
            "before_state": _trim_state(before),
            "after_state": _trim_state(after),
            "crop_hash_before": crop_before,
            "crop_hash_after": crop_after,
        }

        emit_scan_event(
            "click_action",
            f"No observable response for: {text or selector}",
            {"selector": selector, "dead": True},
        )
        issues.append(issue)

    return issues


def classify_click_outcome(
    before: Dict[str, Any],
    after: Dict[str, Any],
    *,
    network_requests: int = 0,
    crop_hash_before: Optional[str] = None,
    crop_hash_after: Optional[str] = None,
    region_hash_before: Optional[str] = None,
    region_hash_after: Optional[str] = None,
    pattern: str = "generic",
) -> Tuple[str, List[str]]:
    """Classify a click as functional, dead, or uncertain."""
    signals: List[str] = []

    if after.get("url") != before.get("url"):
        return "functional", ["url_changed"]

    if network_requests > 0:
        return "functional", ["network_request"]

    if (after.get("title") or "") != (before.get("title") or ""):
        return "functional", ["title_changed"]

    if after.get("visibleTextHash") != before.get("visibleTextHash"):
        signals.append("visible_text_changed")

    if after.get("domFingerprint") != before.get("domFingerprint"):
        signals.append("dom_fingerprint_changed")

    if crop_hash_before and crop_hash_after and crop_hash_before != crop_hash_after:
        signals.append("visual_crop_changed")

    if region_hash_before and region_hash_after and region_hash_before != region_hash_after:
        signals.append("visual_region_changed")

    be = before.get("element") or {}
    ae = after.get("element") or {}

    for key, label in (
        ("ariaSelected", "aria_selected_changed"),
        ("ariaExpanded", "aria_expanded_changed"),
        ("ariaPressed", "aria_pressed_changed"),
    ):
        if be.get(key) != ae.get(key) and (be.get(key) is not None or ae.get(key) is not None):
            signals.append(label)

    if be.get("checked") != ae.get("checked"):
        signals.append("checked_changed")
    if be.get("selected") != ae.get("selected"):
        signals.append("selected_changed")
    if be.get("className") != ae.get("className"):
        signals.append("element_class_changed")
    if be.get("parentClassName") != ae.get("parentClassName"):
        signals.append("parent_class_changed")
    if be.get("containerClassName") != ae.get("containerClassName"):
        signals.append("container_class_changed")
    if be.get("nearbyCards") != ae.get("nearbyCards"):
        signals.append("nearby_content_count_changed")
    if be.get("visibleNearbyImages") != ae.get("visibleNearbyImages"):
        signals.append("carousel_or_image_changed")
    if be.get("tabPanelTextHash") != ae.get("tabPanelTextHash"):
        signals.append("tab_panel_changed")

    if int(after.get("openDetails", 0)) != int(before.get("openDetails", 0)):
        signals.append("details_open_changed")
    if int(after.get("dialogCount", 0)) != int(before.get("dialogCount", 0)):
        signals.append("dialog_changed")
    if after.get("visibleModals") != before.get("visibleModals"):
        signals.append("modal_visibility_changed")
    if after.get("ariaExpandedGlobal") != before.get("ariaExpandedGlobal"):
        signals.append("aria_expanded_global_changed")
    if after.get("ariaSelectedGlobal") != before.get("ariaSelectedGlobal"):
        signals.append("aria_selected_global_changed")
    if after.get("menuVisible") and not before.get("menuVisible"):
        signals.append("dropdown_opened")
    if after.get("activeElement") != before.get("activeElement") and pattern in {
        "tab",
        "accordion",
        "dropdown",
        "toggle",
        "carousel",
        "filter",
        "generic",
    }:
        signals.append("focus_changed")

    if signals:
        return "functional", signals

    # Precision over recall: component-pattern controls without observable change
    # are treated as functional (SPA tabs, carousels, filters often need manual state).
    if pattern in {"tab", "carousel", "accordion", "dropdown", "filter", "toggle"}:
        return "uncertain", ["no_observable_change_component_pattern"]

    return "dead", ["no_observable_change"]


def _state_changed(before: Dict[str, Any], after: Dict[str, Any]) -> bool:
    """Backward-compatible helper used by tests."""
    verdict, _ = classify_click_outcome(before, after)
    return verdict == "functional"


def _element_crop_hash(page, selector: str) -> Optional[str]:
    """Hash a screenshot crop of the target element for visual change detection."""
    try:
        locator = page.locator(selector).first
        if locator.count() == 0:
            return None
        png = locator.screenshot(timeout=2000)
        return hashlib.sha256(png).hexdigest()[:16]
    except Exception:  # noqa: BLE001
        return None


def _region_visual_hash(page, selector: str, padding: int = 80) -> Optional[str]:
    """Hash a padded region around the element — catches nearby content changes."""
    try:
        from PIL import Image  # type: ignore
        import io
    except ImportError:
        return None
    try:
        locator = page.locator(selector).first
        if locator.count() == 0:
            return None
        box = locator.bounding_box()
        if not box:
            return None
        vp = page.viewport_size or {"width": 1280, "height": 720}
        full_png = page.screenshot(timeout=3000)
        img = Image.open(io.BytesIO(full_png)).convert("RGB")
        left = max(0, int(box["x"]) - padding)
        top = max(0, int(box["y"]) - padding)
        right = min(img.width, int(box["x"] + box["width"]) + padding)
        bottom = min(img.height, int(box["y"] + box["height"]) + padding)
        if right <= left or bottom <= top:
            return None
        crop = img.crop((left, top, right, bottom)).resize((min(200, right - left), min(200, bottom - top)))
        buf = io.BytesIO()
        crop.save(buf, format="PNG")
        return hashlib.sha256(buf.getvalue()).hexdigest()[:16]
    except Exception:  # noqa: BLE001
        return None


def _trim_state(state: Dict[str, Any]) -> Dict[str, Any]:
    """Keep evidence payload compact for reports."""
    element = state.get("element") or {}
    return {
        "url": state.get("url"),
        "title": state.get("title"),
        "visibleTextHash": state.get("visibleTextHash"),
        "domFingerprint": state.get("domFingerprint"),
        "ariaSelectedGlobal": state.get("ariaSelectedGlobal"),
        "ariaExpandedGlobal": state.get("ariaExpandedGlobal"),
        "activeElement": state.get("activeElement"),
        "openDetails": state.get("openDetails"),
        "dialogCount": state.get("dialogCount"),
        "menuVisible": state.get("menuVisible"),
        "element": {
            "ariaSelected": element.get("ariaSelected"),
            "ariaExpanded": element.get("ariaExpanded"),
            "ariaPressed": element.get("ariaPressed"),
            "checked": element.get("checked"),
            "className": element.get("className"),
            "nearbyCards": element.get("nearbyCards"),
            "tabPanelTextHash": element.get("tabPanelTextHash"),
        },
    }


def finding_from_issue(issue: Dict[str, Any]) -> Optional[Dict[str, str]]:
    """Shape a probe result for the testing agent."""
    if not issue.get("selector"):
        return None
    return {
        "selector": issue["selector"],
        "text": issue.get("text", ""),
        "page_url": issue.get("page_url", ""),
    }
