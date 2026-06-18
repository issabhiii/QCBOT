"""Broken image and background asset detection."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Set
from urllib.parse import urljoin, urlparse

from ..config import QC_CONFIG
from ..logging_config import get_logger
from ..models import NetworkRequest
from .spatial_suppression import SpatialSuppressor

logger = get_logger(__name__)

DOM_ASSET_PROBE_JS = r"""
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
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity) === 0)
      return false;
    const r = el.getBoundingClientRect();
    return r.width > 2 && r.height > 2;
  };

  const assets = [];
  document.querySelectorAll('img[src]').forEach((img) => {
    const rect = img.getBoundingClientRect();
    const visible = isVisible(img);
    assets.push({
      kind: 'img',
      url: img.currentSrc || img.src,
      selector: describe(img),
      naturalWidth: img.naturalWidth || 0,
      naturalHeight: img.naturalHeight || 0,
      complete: img.complete,
      brokenInDom: visible && img.complete && img.naturalWidth === 0,
      visible,
      bbox: {
        x: Math.round(rect.left),
        y: Math.round(rect.top + window.scrollY),
        width: Math.round(rect.width),
        height: Math.round(rect.height),
      },
    });
  });
  return assets;
}
"""


def collect_broken_assets(
    page,
    page_url: str,
    network_requests: List[NetworkRequest],
) -> List[Dict[str, Any]]:
    """Return verified broken image records — request failed AND not rendered."""
    broken: List[Dict[str, Any]] = []
    seen_urls: Set[str] = set()
    suppressor = SpatialSuppressor(
        QC_CONFIG.spatial_suppression_radius_px,
        QC_CONFIG.max_findings_per_type_per_page,
    )

    failed_image_urls: Set[str] = set()
    for req in network_requests:
        if req.resource_type != "image":
            continue
        if req.failed or (req.status and req.status >= 400):
            normalized = _normalize_asset_url(req.url, page_url)
            if normalized:
                failed_image_urls.add(normalized)

    try:
        page.evaluate("() => { document.querySelectorAll('img[src]').forEach(i => i.scrollIntoView({block:'nearest'})); }")
        page.wait_for_timeout(400)
        dom_assets = page.evaluate(DOM_ASSET_PROBE_JS) or []
    except Exception as exc:  # noqa: BLE001
        logger.debug("DOM asset probe failed: %s", exc)
        dom_assets = []

    dom_by_url: Dict[str, Dict[str, Any]] = {}
    for asset in dom_assets:
        absolute = _normalize_asset_url(asset.get("url", ""), page_url)
        if absolute:
            dom_by_url[absolute] = asset

    for url in failed_image_urls:
        dom = dom_by_url.get(url)
        if dom and not _is_verifiably_broken(dom):
            continue
        selector = dom.get("selector") if dom else None
        bbox = dom.get("bbox") if dom else None
        if not suppressor.admit("broken_images", bbox):
            continue
        if url in seen_urls:
            continue
        seen_urls.add(url)
        broken.append(
            {
                "url": url,
                "selector": selector,
                "kind": "img",
                "reason": "request failed and image not rendered",
                "verified_broken": True,
                "request_failed": True,
                "asset_not_rendered": True,
                "naturalWidth": dom.get("naturalWidth", 0) if dom else 0,
                "bbox": bbox,
            }
        )

    for asset in dom_assets:
        if not asset.get("visible"):
            continue
        if not asset.get("brokenInDom"):
            continue
        absolute = _normalize_asset_url(asset.get("url", ""), page_url)
        if not absolute or absolute in seen_urls:
            continue
        if absolute not in failed_image_urls and asset.get("naturalWidth", 0) > 0:
            continue
        if not suppressor.admit("broken_images", asset.get("bbox")):
            continue
        seen_urls.add(absolute)
        broken.append(
            {
                "url": absolute,
                "selector": asset.get("selector"),
                "kind": "img",
                "reason": "image failed to render in DOM (naturalWidth=0)",
                "verified_broken": True,
                "request_failed": absolute in failed_image_urls,
                "asset_not_rendered": True,
                "naturalWidth": 0,
                "bbox": asset.get("bbox"),
            }
        )

    return broken


def _is_verifiably_broken(dom: Dict[str, Any]) -> bool:
    """Image is broken only when request failed AND not rendered."""
    if dom.get("naturalWidth", 0) > 0:
        return False
    if not dom.get("visible"):
        return False
    return bool(dom.get("brokenInDom") or (dom.get("complete") and dom.get("naturalWidth") == 0))


def _normalize_asset_url(url: str, base: str) -> str:
    if not url or url.startswith("data:") or url.startswith("blob:"):
        return ""
    if url.startswith("//"):
        parsed = urlparse(base)
        url = f"{parsed.scheme}:{url}"
    if not url.startswith(("http://", "https://")):
        url = urljoin(base, url)
    return url.split("?", 1)[0]


def _is_verifiable_asset_url(url: str) -> bool:
    lower = url.lower()
    return any(
        lower.endswith(ext)
        for ext in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".ico", ".avif", ".bmp")
    ) or "/assets/" in lower
