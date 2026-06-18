"""Source attribution and fix recommendation engine.

When QA Agent finds a browser/DOM/layout/accessibility issue and a cloned
repository is available (GitHub mode), this module attempts to identify the
likely source file, line number, component, root cause, and a concrete fix.

Everything is **deterministic and offline** — no AI APIs. Matching is done by
searching the repository for className values, CSS classes, id attributes,
component names, text snippets, route/page files, and Tailwind utility classes.

Public API
----------
* :func:`extract_dom_context` — pull structured DOM hints from a :class:`Finding`.
* :func:`attribute_finding` — search the repo and return the best match.
* :func:`recommend_fix` — derive root cause, suggested fix, and before/after.
* :func:`enrich_findings` — enrich a list of findings in-place.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

from ..config import STATIC_CONFIG
from ..logging_config import get_logger
from ..models import Finding, FindingType, RepoAnalysis

logger = get_logger(__name__)

# --------------------------------------------------------------------------- #
# Data structures
# --------------------------------------------------------------------------- #
@dataclass
class DomContext:
    """Structured DOM/runtime context extracted from a finding."""

    tag: Optional[str] = None
    element_id: Optional[str] = None
    classes: List[str] = field(default_factory=list)
    text_snippet: Optional[str] = None
    dom_path: Optional[str] = None
    parent_hierarchy: List[str] = field(default_factory=list)
    computed_styles: Dict[str, str] = field(default_factory=dict)
    page_url: Optional[str] = None
    page_route: Optional[str] = None
    screenshot: Optional[str] = None
    selector: Optional[str] = None
    html_snippet: Optional[str] = None
    tailwind_classes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tag": self.tag,
            "id": self.element_id,
            "classes": self.classes,
            "text_snippet": self.text_snippet,
            "dom_path": self.dom_path,
            "parent_hierarchy": self.parent_hierarchy,
            "computed_styles": self.computed_styles,
            "page_url": self.page_url,
            "page_route": self.page_route,
            "screenshot": self.screenshot,
            "selector": self.selector,
            "tailwind_classes": self.tailwind_classes,
        }


@dataclass
class AttributionResult:
    """Result of a repository source search."""

    file: Optional[str] = None
    line: Optional[int] = None
    component: Optional[str] = None
    confidence: float = 0.0
    matched_on: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "file": self.file,
            "line": self.line,
            "component": self.component,
            "confidence": round(self.confidence, 2),
            "matched_on": self.matched_on,
        }


@dataclass
class _FileMatch:
    """Internal scored candidate."""

    file: str
    line: int
    score: float
    matched_on: List[str]
    component: Optional[str] = None


# --------------------------------------------------------------------------- #
# Tailwind / CSS utility patterns worth searching for
# --------------------------------------------------------------------------- #
_TAILWIND_RE = re.compile(
    r"\b("
    r"mt-\d+|mb-\d+|my-\d+|pt-\d+|pb-\d+|py-\d+|gap-\d+|space-[xy]-\d+|"
    r"min-h-screen|h-screen|min-h-\[[^\]]+\]|h-\[[^\]]+\]|"
    r"w-\[[^\]]+\]|max-w-\[[^\]]+\]|min-w-\[[^\]]+\]|"
    r"w-full|max-w-full|overflow-hidden|overflow-x-hidden|"
    r"absolute|fixed|relative|sticky|z-\d+|flex-wrap|"
    r"grid-cols-\d+|col-span-\d+"
    r")\b"
)

_SELECTOR_ID_RE = re.compile(r"#([A-Za-z][\w-]*)")
_SELECTOR_CLASS_RE = re.compile(r"\.([A-Za-z_][\w-]*)")
_SELECTOR_TAG_RE = re.compile(r"^([a-z][a-z0-9]*)", re.IGNORECASE)

_CLASSNAME_ATTR_RE = re.compile(
    r"""className\s*=\s*(?:\{\s*)?["'`]([^"'`]+)["'`]""", re.IGNORECASE
)
_CLASS_ATTR_RE = re.compile(r"""class\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
_ID_ATTR_RE = re.compile(r"""id\s*=\s*["']([^"']+)["']""", re.IGNORECASE)


# --------------------------------------------------------------------------- #
# DOM context extraction
# --------------------------------------------------------------------------- #
def extract_dom_context(finding: Finding) -> DomContext:
    """Extract structured DOM context from a finding's fields and evidence."""
    ctx = DomContext(
        page_url=finding.page_url,
        screenshot=finding.screenshot,
        selector=finding.selector,
    )
    if finding.page_url:
        parsed = urlparse(finding.page_url)
        ctx.page_route = parsed.path or "/"

    evidence = finding.evidence or {}

    # Pre-built dom_context from agents (preferred).
    if "dom_context" in evidence and isinstance(evidence["dom_context"], dict):
        dc = evidence["dom_context"]
        ctx.tag = dc.get("tag") or ctx.tag
        ctx.element_id = dc.get("id") or ctx.element_id
        ctx.classes = list(dc.get("classes") or [])
        ctx.text_snippet = dc.get("text_snippet") or ctx.text_snippet
        ctx.dom_path = dc.get("dom_path") or ctx.dom_path
        ctx.parent_hierarchy = list(dc.get("parent_hierarchy") or [])
        ctx.computed_styles = dict(dc.get("computed_styles") or {})
        ctx.tailwind_classes = list(dc.get("tailwind_classes") or [])

    # Parse CSS selector (e.g. div#hero.banner or img.logo).
    if finding.selector:
        _parse_selector(finding.selector, ctx)

    # Parse HTML snippet from axe / a11y evidence.
    html = evidence.get("html") or evidence.get("html_snippet") or ""
    if html:
        ctx.html_snippet = html[:500]
        _parse_html_snippet(html, ctx)

    # Layout evidence may carry a selector for the offending element.
    for key in ("selector", "beforeSelector", "afterSelector", "a", "b"):
        sel = evidence.get(key)
        if isinstance(sel, str) and sel and not ctx.classes:
            _parse_selector(sel, ctx)

    # Text from evidence.
    if not ctx.text_snippet:
        for key in ("text", "snippet", "innerText"):
            val = evidence.get(key)
            if isinstance(val, str) and val.strip():
                ctx.text_snippet = _normalize_text(val)
                break

    # Computed styles from layout probe.
    if evidence.get("computed_styles"):
        ctx.computed_styles.update(evidence["computed_styles"])

    # Collect Tailwind utilities from classes, evidence, and dom_context.
    existing_tw = list(ctx.tailwind_classes)
    ctx.tailwind_classes = list(
        dict.fromkeys(
            existing_tw
            + _TAILWIND_RE.findall(" ".join(ctx.classes))
            + list(evidence.get("tailwind_classes") or [])
            + _TAILWIND_RE.findall(html)
        )
    )

    return ctx


def _parse_selector(selector: str, ctx: DomContext) -> None:
    if not ctx.tag:
        m = _SELECTOR_TAG_RE.match(selector.strip())
        if m:
            ctx.tag = m.group(1).lower()
    if not ctx.element_id:
        m = _SELECTOR_ID_RE.search(selector)
        if m:
            ctx.element_id = m.group(1)
    for cls in _SELECTOR_CLASS_RE.findall(selector):
        if cls not in ctx.classes:
            ctx.classes.append(cls)
    if not ctx.dom_path:
        ctx.dom_path = selector


def _parse_html_snippet(html: str, ctx: DomContext) -> None:
    try:
        from bs4 import BeautifulSoup  # type: ignore
    except Exception:
        return
    try:
        soup = BeautifulSoup(html, "html.parser")
        el = soup.find(True)
        if not el:
            return
        if not ctx.tag:
            ctx.tag = el.name
        if not ctx.element_id and el.get("id"):
            ctx.element_id = el["id"]
        if not ctx.classes and el.get("class"):
            ctx.classes = list(el["class"])
        if not ctx.text_snippet:
            text = el.get_text(strip=True)
            if text:
                ctx.text_snippet = _normalize_text(text)
        # Build parent hierarchy from snippet context.
        parents: List[str] = []
        for parent in el.parents:
            if parent.name in ("html", "[document]", None):
                break
            label = parent.name
            if parent.get("id"):
                label += f"#{parent['id']}"
            elif parent.get("class"):
                label += "." + ".".join(parent["class"][:2])
            parents.append(label)
            if len(parents) >= 4:
                break
        if parents and not ctx.parent_hierarchy:
            ctx.parent_hierarchy = list(reversed(parents))
    except Exception:  # noqa: BLE001
        pass


def _normalize_text(text: str, max_len: int = 60) -> str:
    cleaned = re.sub(r"\s+", " ", text.strip())
    return cleaned[:max_len]


def _component_from_path(file_path: str) -> Optional[str]:
    stem = Path(file_path).stem
    if stem in ("index", "page", "+page"):
        return Path(file_path).parent.name
    # PascalCase component files.
    if stem and stem[0].isupper():
        return stem
    return None


# --------------------------------------------------------------------------- #
# Repository index & search
# --------------------------------------------------------------------------- #
class RepoSearcher:
    """Index and search a cloned repository for source attribution."""

    def __init__(self, repo_path: Path | str, repo_analysis: Optional[RepoAnalysis] = None) -> None:
        self._root = Path(repo_path)
        self._analysis = repo_analysis
        self._file_cache: Dict[str, str] = {}
        self._route_files = self._build_route_file_map()

    def _iter_source_files(self):
        extensions = STATIC_CONFIG.web_extensions | STATIC_CONFIG.python_extensions | frozenset(
            {".css", ".scss", ".sass", ".less", ".html", ".htm"}
        )
        for path in self._root.rglob("*"):
            if not path.is_file():
                continue
            if any(part in STATIC_CONFIG.ignored_dirs for part in path.parts):
                continue
            if path.suffix.lower() not in extensions:
                continue
            try:
                if path.stat().st_size > STATIC_CONFIG.max_file_bytes:
                    continue
            except OSError:
                continue
            yield path

    def _rel(self, path: Path) -> str:
        try:
            return str(path.relative_to(self._root)).replace("\\", "/")
        except ValueError:
            return str(path).replace("\\", "/")

    def _read(self, path: Path) -> str:
        rel = self._rel(path)
        if rel not in self._file_cache:
            try:
                self._file_cache[rel] = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                self._file_cache[rel] = ""
        return self._file_cache[rel]

    def _build_route_file_map(self) -> Dict[str, str]:
        """Map URL routes to likely source files."""
        mapping: Dict[str, str] = {}
        if self._analysis:
            for route in self._analysis.pages + self._analysis.routes:
                norm = route if route.startswith("/") else f"/{route}"
                for path in self._iter_source_files():
                    rel = self._rel(path)
                    if self._route_matches_file(norm, rel):
                        mapping.setdefault(norm, rel)
        # Heuristic scan for page files.
        for path in self._iter_source_files():
            rel = self._rel(path)
            route = self._file_to_route(rel)
            if route:
                mapping.setdefault(route, rel)
        return mapping

    @staticmethod
    def _route_matches_file(route: str, rel_path: str) -> bool:
        parts = route.strip("/").split("/")
        lowered = rel_path.lower().replace("\\", "/")
        if not parts or parts == [""]:
            return lowered.endswith(("pages/index.", "app/page.", "+page.")) or "/index." in lowered
        tail = "/".join(parts)
        return tail in lowered or tail.replace(":", "[") in lowered

    @staticmethod
    def _file_to_route(rel_path: str) -> Optional[str]:
        lowered = rel_path.lower().replace("\\", "/")
        for anchor in ("pages/", "app/", "routes/", "views/"):
            if anchor not in lowered:
                continue
            idx = lowered.index(anchor) + len(anchor)
            rest = rel_path[idx:].replace("\\", "/")
            segs = rest.split("/")
            if not segs:
                continue
            stem = Path(segs[-1]).stem
            if stem.lower() in ("index", "page", "+page"):
                segs = segs[:-1]
            else:
                segs = segs[:-1] + [stem]
            segs = [s for s in segs if s and not (s.startswith("(") and s.endswith(")"))]
            return "/" + "/".join(segs) if segs else "/"
        return None

    def search(self, ctx: DomContext, finding: Finding) -> AttributionResult:
        """Search the repository and return the best attribution match."""
        candidates: List[_FileMatch] = []

        # Static findings already have exact file/line — high confidence.
        if finding.file and finding.line:
            comp = _component_from_path(finding.file)
            return AttributionResult(
                file=finding.file,
                line=finding.line,
                component=comp,
                confidence=0.95,
                matched_on=["static_analysis"],
            )

        # Route-based: prefer the page file for this URL.
        route_file = None
        if ctx.page_route:
            route_file = self._route_files.get(ctx.page_route)
            if not route_file:
                for route, fpath in self._route_files.items():
                    if ctx.page_route.startswith(route) and route != "/":
                        route_file = fpath
                        break

        for path in self._iter_source_files():
            rel = self._rel(path)
            text = self._read(path)
            if not text:
                continue
            score, matched = self._score_file(text, rel, ctx, finding, route_file == rel)
            if score > 0:
                line = self._best_line(text, ctx, matched)
                candidates.append(
                    _FileMatch(
                        file=rel,
                        line=line,
                        score=score,
                        matched_on=matched,
                        component=_component_from_path(rel),
                    )
                )

        if not candidates:
            return AttributionResult()

        candidates.sort(key=lambda c: (-c.score, c.file))
        best = candidates[0]

        # Discard weak route-only or incidental component-name hits.
        substantive = [m for m in best.matched_on if m not in ("route",)]
        if not substantive and best.score < 0.25:
            return AttributionResult()

        confidence = min(1.0, best.score)
        return AttributionResult(
            file=best.file,
            line=best.line,
            component=best.component,
            confidence=confidence,
            matched_on=best.matched_on,
        )

    def _score_file(
        self,
        text: str,
        rel: str,
        ctx: DomContext,
        finding: Finding,
        is_route_file: bool,
    ) -> Tuple[float, List[str]]:
        score = 0.0
        matched: List[str] = []
        text_lower = text.lower()

        if is_route_file:
            score += 0.10
            matched.append("route")

        # id attribute.
        if ctx.element_id:
            patterns = [
                f'id="{ctx.element_id}"',
                f"id='{ctx.element_id}'",
                f'id={{{ctx.element_id}}}',
                f'#{ctx.element_id}',
            ]
            if any(p in text for p in patterns):
                score += 0.40
                matched.append("id")

        # className / class values.
        for cls in ctx.classes:
            if len(cls) < 2:
                continue
            patterns = [
                f'className="{cls}',
                f"className='{cls}",
                f'className={{`{cls}',
                f'className={{"{cls}',
                f'class="{cls}',
                f"class='{cls}",
                f" {cls} ",
                f'"{cls}"',
                f"'{cls}'",
            ]
            if any(p in text for p in patterns):
                score += 0.25
                if "className" not in matched:
                    matched.append("className")
                break  # one class hit is enough per file for className credit

        # Tailwind utilities (strong signal for layout issues).
        for tw in ctx.tailwind_classes:
            if tw in text:
                score += 0.25
                if "tailwind" not in matched:
                    matched.append("tailwind")
                break

        # Component name from selector or class (PascalCase).
        for cls in ctx.classes:
            if cls[0].isupper() and cls in text:
                score += 0.20
                matched.append("component name")
                break

        comp = _component_from_path(rel)
        if comp and re.search(rf"(export\s+(?:default\s+)?(?:function|const)\s+{re.escape(comp)}\b)", text):
            score += 0.10

        # Text snippet.
        if ctx.text_snippet and len(ctx.text_snippet) >= 8:
            snippet = ctx.text_snippet[:40]
            if snippet.lower() in text_lower:
                score += 0.25
                matched.append("text snippet")

        # Tag-specific patterns for a11y.
        if finding.type == FindingType.ACCESSIBILITY:
            if finding.title and "alt" in finding.title.lower() and "<img" in text:
                if 'alt=' not in text or re.search(r"<img[^>]*(?!alt=)[^>]*>", text):
                    score += 0.15
                    matched.append("img element")
            if "label" in finding.title.lower() and "<input" in text:
                score += 0.10
                matched.append("input element")

        # Layout: wide fixed widths.
        if finding.type in (FindingType.LAYOUT, FindingType.RESPONSIVE):
            for pat in (r"width:\s*\d{4}px", r"w-\[\d{4}px\]", r"min-w-\[\d+px\]"):
                if re.search(pat, text):
                    score += 0.12
                    matched.append("fixed width")
                    break

        return score, matched

    def _best_line(self, text: str, ctx: DomContext, matched_on: List[str]) -> int:
        lines = text.splitlines()
        best_line = 1
        best_score = 0

        search_terms: List[str] = []
        if ctx.element_id:
            search_terms.append(ctx.element_id)
        search_terms.extend(ctx.classes[:3])
        search_terms.extend(ctx.tailwind_classes[:3])
        if ctx.text_snippet:
            search_terms.append(ctx.text_snippet[:30])

        for i, line in enumerate(lines, start=1):
            line_score = 0
            line_lower = line.lower()
            for term in search_terms:
                if term and term.lower() in line_lower:
                    line_score += 1
            if line_score > best_score:
                best_score = line_score
                best_line = i

        return best_line if best_score > 0 else 1


# --------------------------------------------------------------------------- #
# Fix recommendation engine
# --------------------------------------------------------------------------- #
def recommend_fix(finding: Finding, ctx: DomContext, attribution: AttributionResult) -> None:
    """Populate root_cause, suggested_fix, and before_after_example on a finding."""
    title_lower = finding.title.lower()
    ftype = finding.type

    if ftype == FindingType.LAYOUT:
        if "vertical gap" in title_lower or "excessive" in title_lower:
            finding.root_cause = (
                "Excessive vertical spacing between content sections, likely caused by "
                "large margin/padding, min-height, or an empty spacer element."
            )
            tw = ctx.tailwind_classes
            if any(c.startswith(("mt-", "my-", "py-", "gap-", "space-")) for c in tw):
                culprit = next(c for c in tw if c.startswith(("mt-", "my-", "py-", "gap-", "space-")))
                finding.suggested_fix = (
                    f"Reduce Tailwind spacing utility `{culprit}` or replace with a smaller "
                    f"value (e.g. `{culprit.replace('-96', '-8').replace('-64', '-8')}`)."
                )
                finding.before_after_example = (
                    f'// Before\n<div className="{culprit} ...">\n\n'
                    f'// After\n<div className="{culprit.replace("-96", "-8").replace("-64", "-8")} ...">'
                )
            else:
                finding.suggested_fix = (
                    "Reduce margin-top/margin-bottom, padding, gap, or min-height on the "
                    "section wrapper. Consider using consistent spacing tokens."
                )
                finding.before_after_example = (
                    "// Before\n<section style={{ marginTop: 380 }}>\n\n"
                    "// After\n<section className=\"mt-8\">"
                )
        elif "horizontal overflow" in title_lower or "extends beyond" in title_lower:
            finding.root_cause = (
                "An element is wider than the viewport, causing horizontal scroll. "
                "Common causes: fixed pixel widths, negative margins, or missing max-width."
            )
            tw = ctx.tailwind_classes
            if any("w-[" in c or c == "w-screen" for c in tw):
                finding.suggested_fix = (
                    "Replace fixed Tailwind width (e.g. w-[2200px]) with responsive "
                    "utilities: w-full, max-w-full, or max-w-screen-xl."
                )
                finding.before_after_example = (
                    "// Before\n<div className=\"w-[2200px]\">\n\n"
                    "// After\n<div className=\"w-full max-w-full overflow-x-hidden\">"
                )
            else:
                finding.suggested_fix = (
                    "Add max-width: 100%, use w-full / max-w-full, enable flex-wrap, "
                    "and audit fixed pixel widths at the affected breakpoint."
                )
                finding.before_after_example = (
                    "/* Before */\n.container { width: 2200px; }\n\n"
                    "/* After */\n.container { width: 100%; max-width: 100%; overflow-x: hidden; }"
                )
        else:
            finding.root_cause = finding.description
            finding.suggested_fix = finding.recommendation or "Review layout CSS for this breakpoint."

    elif ftype == FindingType.RESPONSIVE:
        if "overlap" in title_lower:
            finding.root_cause = (
                "Two or more content blocks overlap, often due to absolute/fixed "
                "positioning, negative margins, or incorrect z-index stacking."
            )
            finding.suggested_fix = (
                "Review positioning: prefer flex/grid layout over absolute positioning. "
                "Check z-index values and remove negative margins causing overlap."
            )
            finding.before_after_example = (
                "// Before\n<div className=\"absolute top-0\">...</div>\n\n"
                "// After\n<div className=\"relative flex flex-col gap-4\">...</div>"
            )
        elif "extends beyond" in title_lower or "off-screen" in title_lower:
            finding.root_cause = "Element renders outside the viewport at this breakpoint."
            finding.suggested_fix = (
                "Constrain element width with max-w-full, add overflow-x-hidden on the "
                "parent, and use responsive width utilities."
            )
            finding.before_after_example = (
                "// Before\n<div className=\"w-[600px]\">\n\n"
                "// After\n<div className=\"w-full max-w-full sm:w-auto\">"
            )
        else:
            finding.root_cause = finding.description
            finding.suggested_fix = finding.recommendation or "Audit media queries and container widths."

    elif ftype == FindingType.ACCESSIBILITY:
        if "alt" in title_lower:
            finding.root_cause = "Image element is missing an alt attribute for screen readers."
            finding.suggested_fix = (
                "Add a descriptive alt attribute. Use alt=\"\" for purely decorative images."
            )
            finding.before_after_example = (
                "// Before\n<img src=\"/logo.png\" />\n\n"
                "// After\n<img src=\"/logo.png\" alt=\"Company logo\" />"
            )
        elif "label" in title_lower:
            finding.root_cause = "Form control has no associated accessible label."
            finding.suggested_fix = (
                "Add a <label htmlFor=\"...\"> or an aria-label / aria-labelledby attribute."
            )
            finding.before_after_example = (
                "// Before\n<input type=\"text\" name=\"email\" />\n\n"
                "// After\n<label htmlFor=\"email\">Email</label>\n"
                "<input id=\"email\" type=\"text\" name=\"email\" />"
            )
        elif "accessible name" in title_lower or "without accessible" in title_lower:
            finding.root_cause = "Interactive element has no visible text or aria-label."
            finding.suggested_fix = "Provide visible button/link text or add aria-label."
            finding.before_after_example = (
                "// Before\n<button><IconClose /></button>\n\n"
                "// After\n<button aria-label=\"Close dialog\"><IconClose /></button>"
            )
        elif "language" in title_lower:
            finding.root_cause = "Document is missing a lang attribute on <html>."
            finding.suggested_fix = 'Set <html lang="en"> (or the correct locale).'
            finding.before_after_example = (
                "// Before\n<html>\n\n// After\n<html lang=\"en\">"
            )
        else:
            finding.root_cause = finding.description
            finding.suggested_fix = finding.recommendation or "Fix the WCAG violation noted."

    elif ftype == FindingType.CONSOLE:
        if "hydration" in title_lower:
            finding.root_cause = (
                "Server-rendered HTML does not match client-rendered markup, causing "
                "a React/SSR hydration mismatch."
            )
            finding.suggested_fix = (
                "Ensure identical markup on server and client. Avoid Date.now(), "
                "random IDs, or browser-only APIs during SSR. Check conditional rendering."
            )
        elif "error" in title_lower:
            finding.root_cause = "A JavaScript runtime error occurred in the browser."
            loc = (finding.evidence or {}).get("location", "")
            finding.suggested_fix = (
                f"Open DevTools, reproduce the error, and inspect the stack trace. "
                f"{'Source: ' + loc if loc else 'Check the component that mounts on this page.'}"
            )
        else:
            finding.root_cause = finding.description
            finding.suggested_fix = finding.recommendation or "Resolve the console warning."

    elif ftype == FindingType.NETWORK:
        status = (finding.evidence or {}).get("status")
        url = (finding.evidence or {}).get("url", finding.page_url or "")
        if status and int(status) >= 500:
            finding.root_cause = f"Server returned HTTP {status} for {url}."
            finding.suggested_fix = (
                "Check server logs for the failing endpoint. Verify database connectivity, "
                "auth middleware, and unhandled exceptions in the route handler."
            )
        elif status and int(status) >= 400:
            finding.root_cause = f"Client or routing error HTTP {status} for {url}."
            finding.suggested_fix = (
                "Verify the route exists, the asset path is correct, and links point "
                "to valid endpoints. Check for typos in href/src attributes."
            )
        elif (finding.evidence or {}).get("failed"):
            finding.root_cause = f"Network request failed: {url}."
            finding.suggested_fix = (
                "Confirm the resource URL is correct and the server is reachable. "
                "Check CORS headers for cross-origin requests."
            )
        else:
            finding.root_cause = finding.description
            finding.suggested_fix = finding.recommendation or "Optimise or fix the slow/failing request."

    elif ftype == FindingType.STATIC_CODE:
        if "secret" in title_lower:
            finding.root_cause = "Hard-coded credential detected in source code."
            finding.suggested_fix = (
                "Move the value to an environment variable (process.env / os.environ) "
                "and add the key to .env.example. Rotate the exposed credential."
            )
            finding.before_after_example = (
                "// Before\nconst apiKey = \"sk_live_...\";\n\n"
                "// After\nconst apiKey = process.env.API_KEY;"
            )
        elif "alt" in title_lower:
            finding.root_cause = "JSX <img> element lacks an alt attribute."
            finding.suggested_fix = 'Add alt="descriptive text" or alt="" for decorative images.'
            finding.before_after_example = (
                "// Before\n<img src={logo} />\n\n// After\n<img src={logo} alt=\"Logo\" />"
            )
        elif "label" in title_lower:
            finding.root_cause = "Form field in JSX/HTML lacks an accessible label."
            finding.suggested_fix = "Associate a <label> or add aria-label to the control."
        elif "unused" in title_lower:
            finding.root_cause = "Dead code increases bundle size and maintenance burden."
            finding.suggested_fix = "Remove the unused variable/import or prefix with '_' if intentional."
        elif "todo" in title_lower or "fixme" in title_lower:
            finding.root_cause = "Unresolved development note left in production code."
            finding.suggested_fix = "Resolve the TODO or track it in your issue tracker."
        else:
            finding.root_cause = finding.description
            finding.suggested_fix = finding.recommendation or "Address the flagged code issue."

    elif ftype == FindingType.FUNCTIONAL:
        finding.root_cause = finding.description
        finding.suggested_fix = finding.recommendation or "Verify the page loads and renders correctly."

    else:
        finding.root_cause = finding.description
        finding.suggested_fix = finding.recommendation or ""


def detect_deploy_url(repo_path: Path | str, repo_url: Optional[str] = None) -> Optional[str]:
    """Return a verified deploy URL using deployment discovery (no scan events)."""
    from .deployment_discovery import discover_candidates, verify_deployment_url, _allow_localhost_deployment

    candidates, _ = discover_candidates(repo_path, repo_url)
    for candidate in candidates:
        if candidate.is_localhost and not _allow_localhost_deployment():
            continue
        ok, _ = verify_deployment_url(candidate.normalized_url())
        if ok:
            return candidate.normalized_url()
    return None


# --------------------------------------------------------------------------- #
# Public enrichment API
# --------------------------------------------------------------------------- #
def attribute_finding(
    finding: Finding,
    repo_path: Path | str,
    repo_analysis: Optional[RepoAnalysis] = None,
) -> AttributionResult:
    """Attribute a single finding to a source file in the repository."""
    ctx = extract_dom_context(finding)
    searcher = RepoSearcher(repo_path, repo_analysis)
    return searcher.search(ctx, finding)


def enrich_finding(
    finding: Finding,
    repo_path: Path | str,
    repo_analysis: Optional[RepoAnalysis] = None,
) -> Finding:
    """Enrich a finding with attribution and fix recommendations."""
    ctx = extract_dom_context(finding)
    attribution = attribute_finding(finding, repo_path, repo_analysis)

    finding.likely_file = attribution.file or finding.file
    finding.likely_line = attribution.line or finding.line
    finding.likely_component = attribution.component
    finding.attribution_confidence = attribution.confidence if attribution.file else None
    finding.matched_on = attribution.matched_on

    # Store DOM context in evidence for the report.
    finding.evidence.setdefault("dom_context", ctx.to_dict())
    if attribution.file:
        finding.evidence["attribution"] = attribution.to_dict()

    recommend_fix(finding, ctx, attribution)

    # Promote likely source to file/line when static fields absent.
    if not finding.file and finding.likely_file:
        finding.file = finding.likely_file
    if not finding.line and finding.likely_line:
        finding.line = finding.likely_line

    return finding


def enrich_findings(
    findings: List[Finding],
    repo_path: Path | str,
    repo_analysis: Optional[RepoAnalysis] = None,
) -> List[Finding]:
    """Enrich all findings with source attribution and fix recommendations."""
    if not repo_path or not Path(repo_path).exists():
        logger.warning("Attribution skipped: repo path missing")
        for f in findings:
            ctx = extract_dom_context(f)
            recommend_fix(f, ctx, AttributionResult())
        return findings

    logger.info("Attributing %d findings against %s", len(findings), repo_path)
    enriched = [enrich_finding(f, repo_path, repo_analysis) for f in findings]
    attributed = sum(1 for f in enriched if f.likely_file)
    logger.info("Attribution complete: %d/%d findings mapped to source", attributed, len(findings))
    return enriched
