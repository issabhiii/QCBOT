"""SPA / client-side routing navigation helpers.

Treats the user-provided seed URL as the canonical app root. Discovery happens
through rendered, clickable UI — not guessed route URLs or domain-root crawling.
"""

from __future__ import annotations

from typing import Any, Dict, List
from urllib.parse import urldefrag, urljoin, urlparse

NAV_DISCOVERY_JS = r"""
() => {
  const describe = (el) => {
    if (!el || !el.tagName) return null;
    if (el.id) return '#' + CSS.escape(el.id);

    const tag = el.tagName.toLowerCase();
    const href = el.getAttribute('href');
    if (tag === 'a' && href) {
      const attr = href.replace(/\\/g, '\\\\').replace(/"/g, '\\"');
      return `a[href="${attr}"]`;
    }

    const testId = el.getAttribute('data-testid');
    if (testId) return `[data-testid="${testId.replace(/"/g, '\\"')}"]`;

    const parent = el.parentElement;
    if (!parent) return tag;
    const siblings = Array.from(parent.children).filter((n) => n.tagName === el.tagName);
    const idx = siblings.indexOf(el) + 1;
    let parentSel = parent.id ? '#' + CSS.escape(parent.id) : parent.tagName.toLowerCase();
    if (!parent.id && parent.className && typeof parent.className === 'string') {
      const pcls = parent.className.trim().split(/\s+/).slice(0, 1).join('.');
      if (pcls) parentSel += '.' + pcls;
    }
    return `${parentSel} > ${tag}:nth-of-type(${idx})`;
  };

  const isVisible = (el) => {
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity) === 0)
      return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };

  const skipHref = (href) => {
    if (!href) return true;
    const h = href.trim().toLowerCase();
    return !h || h.startsWith('#') || h.startsWith('mailto:') || h.startsWith('tel:')
      || h.startsWith('javascript:');
  };

  const items = [];
  const seen = new Set();
  const selectors = [
    'nav a[href]',
    'header a[href]',
    'footer a[href]',
    'main a[href]',
    'a[href]',
    'button',
    '[role="button"]',
    '[role="link"]',
    '[role="menuitem"]',
  ];

  for (const query of selectors) {
    for (const el of document.querySelectorAll(query)) {
      if (!isVisible(el)) continue;
      if (el.closest('[aria-hidden="true"]')) continue;
      const selector = describe(el);
      if (!selector || seen.has(selector)) continue;
      seen.add(selector);

      const href = el.getAttribute('href');
      const text = (el.textContent || '').trim().slice(0, 120);
      const tag = el.tagName.toLowerCase();
      const isNavControl = tag === 'button' || el.getAttribute('role') === 'button'
        || (tag === 'a' && (!href || href.startsWith('#')));

      if (tag === 'a' && skipHref(href)) {
        if (!href || href.startsWith('#')) continue;
      }

      items.push({
        selector,
        text,
        href: href || null,
        tag,
        isNavControl,
        inNav: !!el.closest('nav, header, footer, [role="navigation"]'),
      });
      if (items.length >= 40) return items;
    }
  }
  return items;
}
"""


def canonical_seed(url: str) -> str:
    """Preserve the user-provided URL; only remove fragments."""
    url, _ = urldefrag(url.strip())
    return url


def normalize_app_url(url: str) -> str:
    """Normalize visit URLs for dedup while keeping all path segments."""
    from urllib.parse import urlunparse

    parsed = urlparse(canonical_seed(url))
    path = parsed.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    return urlunparse((parsed.scheme, parsed.netloc, path, parsed.params, parsed.query, ""))


def app_path_prefix(seed_url: str) -> str:
    """Directory prefix for subpath deployments (e.g. GitHub Pages)."""
    parsed = urlparse(canonical_seed(seed_url))
    path = parsed.path or "/"
    if path == "/":
        return "/"
    return path if path.endswith("/") else f"{path}/"


def is_same_origin(seed_url: str, candidate_url: str) -> bool:
    seed = urlparse(canonical_seed(seed_url))
    cand = urlparse(canonical_seed(candidate_url))
    return (seed.scheme, seed.netloc) == (cand.scheme, cand.netloc)


def is_in_app_scope(seed_url: str, candidate_url: str) -> bool:
    """True when candidate URL stays within the seed app path (not domain root)."""
    if not is_same_origin(seed_url, candidate_url):
        return False
    prefix = app_path_prefix(seed_url)
    if prefix == "/":
        return True
    cand_path = urlparse(canonical_seed(candidate_url)).path or "/"
    base = prefix.rstrip("/")
    return cand_path == base or cand_path.startswith(base + "/") or cand_path + "/" == prefix


def resolve_href(href: str, base_url: str) -> str:
    """Resolve a rendered href against the current page URL."""
    return urljoin(base_url, href.strip())


def is_github_pages_host(url: str) -> bool:
    host = (urlparse(url).netloc or "").lower()
    return host.endswith(".github.io")


def discover_navigation_targets(page) -> List[Dict[str, Any]]:
    """Return visible navigation/interaction targets from the live DOM."""
    try:
        return page.evaluate(NAV_DISCOVERY_JS) or []
    except Exception:  # noqa: BLE001
        return []
