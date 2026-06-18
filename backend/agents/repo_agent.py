"""Agent 1 - Repository Analysis Agent.

Responsibilities:

1. Clone a GitHub repository locally (via :class:`GitHubService`).
2. Detect the primary framework (via :mod:`framework_detector`).
3. Discover the application structure - pages, routes, components, APIs and
   forms - using framework-aware, deterministic heuristics.

The agent produces a :class:`~backend.models.RepoAnalysis` that downstream
agents (static analysis, reporting) consume.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional, Set

from ..config import STATIC_CONFIG
from ..logging_config import get_logger
from ..models import RepoAnalysis, RepoForm
from ..services import framework_detector
from ..services.github_service import GitHubService

logger = get_logger(__name__)

_MAX_ITEMS = 300
_PAGE_DIR_NAMES = {"pages", "views", "routes", "screens"}
_COMPONENT_DIR_NAMES = {"components", "component"}

# Backend route extraction patterns.
_PY_ROUTE_RE = re.compile(
    r"@(?:app|router|api)\.(get|post|put|delete|patch)\(\s*[\"']([^\"']+)[\"']", re.IGNORECASE
)
_FLASK_ROUTE_RE = re.compile(r"@(?:app|bp|blueprint)\.route\(\s*[\"']([^\"']+)[\"']", re.IGNORECASE)
_DJANGO_ROUTE_RE = re.compile(r"\b(?:re_)?path\(\s*[\"']([^\"']*)[\"']", re.IGNORECASE)
_EXPRESS_ROUTE_RE = re.compile(
    r"\b(?:app|router)\.(get|post|put|delete|patch|use)\(\s*[\"']([^\"']+)[\"']", re.IGNORECASE
)
_FORM_TAG_RE = re.compile(r"<form\b", re.IGNORECASE)


class RepoAgent:
    """Clone and statically understand a repository."""

    def __init__(self, github_service: Optional[GitHubService] = None) -> None:
        self._github = github_service or GitHubService()

    # ------------------------------------------------------------------ #
    def analyze(self, repo_url: str) -> RepoAnalysis:
        """Clone ``repo_url`` and analyse it. Caller owns cleanup of the path."""
        local_path = self._github.clone(repo_url)
        analysis = self.analyze_local(local_path, repo_url=repo_url)
        return analysis

    def analyze_local(self, repo_path: Path | str, repo_url: Optional[str] = None) -> RepoAnalysis:
        """Analyse an already-available local repository directory."""
        root = Path(repo_path)
        framework = framework_detector.detect_framework(root)
        logger.info("Detected framework: %s", framework)

        analysis = RepoAnalysis(
            framework=framework,
            languages=framework_detector.detect_languages(root),
            package_managers=framework_detector.detect_package_managers(root),
            local_path=str(root),
            repo_url=repo_url,
        )

        self._discover_structure(root, framework, analysis)
        logger.info(
            "Structure: %d pages, %d components, %d apis, %d forms",
            len(analysis.pages),
            len(analysis.components),
            len(analysis.apis),
            len(analysis.forms),
        )
        return analysis

    # ------------------------------------------------------------------ #
    def _discover_structure(self, root: Path, framework: str, analysis: RepoAnalysis) -> None:
        pages: Set[str] = set()
        components: Set[str] = set()
        apis: Set[str] = set()
        forms: List[RepoForm] = []

        for path in self._iter_files(root):
            rel = self._rel(path, root)
            suffix = path.suffix.lower()

            if suffix in STATIC_CONFIG.web_extensions:
                self._classify_web_file(path, root, rel, pages, components, apis, forms)
            elif suffix in STATIC_CONFIG.python_extensions:
                self._extract_python_routes(path, rel, apis)

        analysis.pages = sorted(pages)[:_MAX_ITEMS]
        analysis.routes = analysis.pages  # frontend routes mirror pages
        analysis.components = sorted(components)[:_MAX_ITEMS]
        analysis.apis = sorted(apis)[:_MAX_ITEMS]
        analysis.forms = forms[:_MAX_ITEMS]

    def _iter_files(self, root: Path):
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            if any(part in STATIC_CONFIG.ignored_dirs for part in path.parts):
                continue
            suffix = path.suffix.lower()
            if suffix not in (STATIC_CONFIG.web_extensions | STATIC_CONFIG.python_extensions):
                continue
            try:
                if path.stat().st_size > STATIC_CONFIG.max_file_bytes:
                    continue
            except OSError:
                continue
            yield path

    def _classify_web_file(
        self,
        path: Path,
        root: Path,
        rel: str,
        pages: Set[str],
        components: Set[str],
        apis: Set[str],
        forms: List[RepoForm],
    ) -> None:
        parts = [p.lower() for p in path.parts]
        text = self._read(path)

        # API routes (Next.js style).
        if "api" in parts and ("pages" in parts or "app" in parts):
            route = self._route_from_pages(path, root)
            if route:
                apis.add(route)
        # Express/Node route extraction.
        if text and path.suffix.lower() in {".js", ".ts"}:
            for match in _EXPRESS_ROUTE_RE.finditer(text):
                method, route = match.group(1).lower(), match.group(2)
                if method != "use" and route.startswith("/"):
                    apis.add(route)

        route = self._page_route(path, root)
        if route is not None:
            pages.add(route)
        elif any(seg in _COMPONENT_DIR_NAMES for seg in parts):
            components.add(rel)

        # Forms.
        if text and _FORM_TAG_RE.search(text):
            forms.append(
                RepoForm(name=self._form_name(path), file=rel, line=self._first_form_line(text))
            )
        elif "form" in path.stem.lower() and path.stem.lower() != "form":
            forms.append(RepoForm(name=self._form_name(path), file=rel))

    # ------------------------------------------------------------------ #
    def _page_route(self, path: Path, root: Path) -> Optional[str]:
        parts = [p.lower() for p in path.parts]
        name = path.name.lower()

        # SvelteKit / Nuxt3 app router style.
        if name.startswith("+page") or name == "page.tsx" or name == "page.jsx" or name in {
            "page.ts",
            "page.js",
        }:
            return self._route_from_app(path, root)

        if any(seg in _PAGE_DIR_NAMES for seg in parts):
            return self._route_from_pages(path, root)

        # Astro pages.
        if path.suffix.lower() == ".astro" and "pages" in parts:
            return self._route_from_pages(path, root)
        return None

    @staticmethod
    def _route_from_pages(path: Path, root: Path) -> Optional[str]:
        parts = list(path.relative_to(root).parts)
        anchor = None
        for name in ("pages", "views", "routes", "screens"):
            if name in [p.lower() for p in parts]:
                anchor = [p.lower() for p in parts].index(name)
                break
        if anchor is None:
            return None
        segs = parts[anchor + 1 :]
        if not segs:
            return None
        stem = Path(segs[-1]).stem
        skip = {"_app", "_document", "_error", "layout", "+layout", "index", "+page"}
        route_parts = segs[:-1] + ([] if stem.lower() in skip else [stem])
        route = "/" + "/".join(route_parts)
        route = route.replace("[", ":").replace("]", "")
        route = re.sub(r"/+", "/", route)
        return route if route else "/"

    @staticmethod
    def _route_from_app(path: Path, root: Path) -> Optional[str]:
        parts = list(path.relative_to(root).parts)
        lowered = [p.lower() for p in parts]
        anchor = None
        for name in ("app", "routes"):
            if name in lowered:
                anchor = lowered.index(name)
                break
        if anchor is None:
            return "/"
        segs = parts[anchor + 1 : -1]  # drop the page file itself
        segs = [s for s in segs if not (s.startswith("(") and s.endswith(")"))]  # route groups
        route = "/" + "/".join(segs)
        route = route.replace("[", ":").replace("]", "")
        return re.sub(r"/+", "/", route) or "/"

    def _extract_python_routes(self, path: Path, rel: str, apis: Set[str]) -> None:
        text = self._read(path)
        if not text:
            return
        for match in _PY_ROUTE_RE.finditer(text):
            apis.add(match.group(2))
        for match in _FLASK_ROUTE_RE.finditer(text):
            apis.add(match.group(1))
        if path.name == "urls.py":
            for match in _DJANGO_ROUTE_RE.finditer(text):
                route = match.group(1)
                apis.add("/" + route.lstrip("/"))

    # ------------------------------------------------------------------ #
    @staticmethod
    def _form_name(path: Path) -> str:
        return path.stem

    @staticmethod
    def _first_form_line(text: str) -> Optional[int]:
        for i, line in enumerate(text.splitlines(), start=1):
            if _FORM_TAG_RE.search(line):
                return i
        return None

    @staticmethod
    def _read(path: Path) -> Optional[str]:
        try:
            return path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None

    @staticmethod
    def _rel(path: Path, root: Path) -> str:
        try:
            return str(path.relative_to(root)).replace("\\", "/")
        except ValueError:
            return str(path).replace("\\", "/")
