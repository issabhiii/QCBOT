"""Agent 2 - Exploration Agent.

Discovers pages starting from the user-provided canonical URL. For browser
exploration, navigation follows visible UI interactions (SPA-safe). HTTP fallback
uses scoped link crawling without leaving the app path prefix.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Callable, Deque, List, Optional, Set, Tuple

from ..config import THRESHOLDS, Thresholds
from ..logging_config import get_logger
from ..models import PageCapture
from ..services.playwright_service import Explorer, create_explorer
from ..services.spa_navigation import canonical_seed, is_in_app_scope
from ..services.url_filters import is_crawlable_url

logger = get_logger(__name__)


@dataclass(frozen=True)
class _QueuedUrl:
    url: str
    depth: int


class ExplorationAgent:
    """Discover and capture pages of a website."""

    def __init__(
        self,
        explorer_factory: Callable[[], Explorer] = create_explorer,
        thresholds: Thresholds = THRESHOLDS,
    ) -> None:
        self._explorer_factory = explorer_factory
        self._thresholds = thresholds

    def explore(self, seed_url: str, report_id: str) -> List[PageCapture]:
        """Crawl from ``seed_url`` and return captures for each visited page."""
        seed = canonical_seed(seed_url)
        explorer = self._explorer_factory()
        logger.info("Exploration starting at %s using %s back-end", seed, explorer.name)

        with explorer:
            if getattr(explorer, "rich", False) and hasattr(explorer, "explore_app"):
                captures = explorer.explore_app(seed, report_id)
                logger.info("Interactive exploration captured %d pages", len(captures))
                return captures
            return self._explore_http_scoped(seed, report_id, explorer)

    def _explore_http_scoped(
        self, seed: str, report_id: str, explorer: Explorer
    ) -> List[PageCapture]:
        """Scoped BFS for HTTP explorer — stays within app path, no domain-root drift."""
        visited: Set[str] = set()
        captures: List[PageCapture] = []
        queue: Deque[_QueuedUrl] = deque([_QueuedUrl(seed, 0)])

        while queue and len(captures) < self._thresholds.max_pages:
            item = queue.popleft()
            url = item.url
            depth = item.depth
            if url in visited:
                continue
            if not is_crawlable_url(url) or not is_in_app_scope(seed, url):
                visited.add(url)
                continue
            visited.add(url)

            logger.info("Capturing [%d/%d] %s", len(captures) + 1, self._thresholds.max_pages, url)
            from ..services.event_bus import emit_scan_event, update_scan_state

            emit_scan_event("page_scanning", f"Opening {url}", {"url": url, "index": len(captures) + 1})
            update_scan_state(current_page=url, current_action=f"Scanning {url}")
            capture = explorer.capture_page(url, report_id)
            capture.discovered_via = "seed" if url == seed else "direct"
            captures.append(capture)
            emit_scan_event(
                "page_discovered",
                f"Captured {url} — {len(capture.links)} links",
                {"url": url, "links": len(capture.links), "status": capture.status},
            )

            if depth >= self._thresholds.max_depth:
                continue
            for link in capture.links:
                norm = canonical_seed(link)
                if not is_crawlable_url(norm) or not is_in_app_scope(seed, norm):
                    continue
                if norm not in visited and not any(q.url == norm for q in queue):
                    queue.append(_QueuedUrl(norm, depth + 1))

        logger.info("Exploration captured %d pages", len(captures))
        return captures
