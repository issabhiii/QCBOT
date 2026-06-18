"""Build a per-scan site dictionary from rendered page content.

Learns product names, plan labels, and branded terminology so the spellchecker
does not flag legitimate on-site vocabulary as typos.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Dict, List, Set

from ..logging_config import get_logger
from ..models import PageCapture

logger = get_logger(__name__)

# Title-case or branded tokens (Ooredoo, UrbanPoint, eSIM)
_BRAND_TOKEN = re.compile(r"\b([A-Z][a-z]+(?:[A-Z][a-z]+)*|[A-Z]{2,}[a-z]+)\b")
# ALL-CAPS acronyms seen on enterprise sites (2–8 chars)
_ACRONYM = re.compile(r"\b[A-Z]{2,8}\b")
_MIN_REPEAT = 2


def build_site_dictionary(pages: List[PageCapture]) -> Set[str]:
    """Return whitelist terms learned from navigation, headings, and repeated copy."""
    counter: Counter[str] = Counter()
    nav_terms: Set[str] = set()

    for page in pages:
        if not page.html or page.is_file_download:
            continue
        try:
            from bs4 import BeautifulSoup  # type: ignore
        except Exception:  # noqa: BLE001
            continue

        soup = BeautifulSoup(page.html, "html.parser")
        _collect_nav_terms(soup, nav_terms)
        _collect_headings(soup, counter)
        _collect_product_sections(soup, counter)
        _collect_repeated_tokens(soup.get_text(" ", strip=True), counter)

    whitelist: Set[str] = set()
    for term, count in counter.items():
        if count >= _MIN_REPEAT:
            whitelist.add(term)
            whitelist.add(term.lower())

    for term in nav_terms:
        whitelist.add(term)
        whitelist.add(term.lower())
        # Split CamelCase parts (UrbanPoint -> Urban, Point) only for nav singles
        for part in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?=[A-Z]|$)", term):
            if len(part) >= 3:
                whitelist.add(part)
                whitelist.add(part.lower())

    logger.debug("Site dictionary learned %d terms from %d pages", len(whitelist), len(pages))
    return whitelist


def _collect_nav_terms(soup, nav_terms: Set[str]) -> None:
    for nav in soup.find_all(["nav", "header", "footer"]):
        for el in nav.find_all(["a", "button", "span", "li"]):
            text = (el.get_text(strip=True) or "")[:80]
            if 2 <= len(text) <= 40:
                nav_terms.add(text)
                for token in _BRAND_TOKEN.findall(text):
                    nav_terms.add(token)


def _collect_headings(soup, counter: Counter) -> None:
    for tag in ("h1", "h2", "h3", "h4"):
        for el in soup.find_all(tag):
            text = el.get_text(strip=True)
            for token in _BRAND_TOKEN.findall(text):
                counter[token] += 1
            for token in _ACRONYM.findall(text):
                if len(token) >= 2:
                    counter[token] += 1


def _collect_product_sections(soup, counter: Counter) -> None:
    selectors = (
        "[class*='product']",
        "[class*='plan']",
        "[class*='pricing']",
        "[class*='card']",
        "[class*='hero']",
        "main",
    )
    seen = set()
    for sel in selectors:
        for el in soup.select(sel):
            if id(el) in seen:
                continue
            seen.add(id(el))
            text = el.get_text(" ", strip=True)[:2000]
            for token in _BRAND_TOKEN.findall(text):
                counter[token] += 1


def _collect_repeated_tokens(text: str, counter: Counter) -> None:
    for token in _BRAND_TOKEN.findall(text):
        if len(token) >= 3:
            counter[token] += 1
