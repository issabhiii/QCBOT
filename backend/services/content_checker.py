"""Content quality checker — spelling, placeholders, copy issues.

Biased toward avoiding false positives on enterprise / telecom sites.
Uses a global dictionary plus a per-scan site dictionary.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from ..config import BACKEND_DIR, QC_CONFIG
from ..logging_config import get_logger
from ..models import Finding, FindingType, PageCapture, Severity
from .site_dictionary_builder import build_site_dictionary

logger = get_logger(__name__)

# --- patterns ---
_URL_RE = re.compile(r"https?://|www\.", re.I)
_EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w.-]+\.\w+\b")
_PHONE_RE = re.compile(r"\b\+?\d[\d\s\-().]{7,}\d\b")
_ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]+")
_SKU_RE = re.compile(r"\b[A-Z]{0,3}\d{3,}[A-Z0-9\-]*\b")
_WORD_RE = re.compile(r"\b[a-zA-Z]{3,}\b")
_CAMEL_BRAND_RE = re.compile(r"\b[A-Z][a-z]+[A-Z][a-zA-Z]*\b")
_REPEATED_WORD = re.compile(r"\b(\w+)\s+\1\b", re.I)

_PLACEHOLDER_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\blorem ipsum\b", re.I), "Lorem ipsum"),
    (re.compile(r"\bTODO\b"), "TODO"),
    (re.compile(r"\bFIXME\b"), "FIXME"),
    (re.compile(r"\bXXX\b"), "XXX"),
    (re.compile(r"\b(coming soon|under construction)\b", re.I), "coming soon"),
    (re.compile(r"\b(dummy|test page|sample text|replace me)\b", re.I), "placeholder"),
    (re.compile(r"\bplaceholder\b", re.I), "placeholder"),
)

# Obvious typo → correction for HIGH confidence without spellchecker
_KNOWN_TYPOS: Dict[str, str] = {
    "seconday": "secondary",
    "buisness": "business",
    "recieve": "receive",
    "succesfully": "successfully",
    "occured": "occurred",
    "seperate": "separate",
    "definately": "definitely",
    "accomodate": "accommodate",
    "wich": "which",
    "teh": "the",
}

_SPELLCHECKER = None
_GLOBAL_DICT: Optional[Set[str]] = None


@dataclass
class ContentQCResult:
    """Structured content QA output for a scan."""

    findings: List[Finding] = field(default_factory=list)
    suggestions: List[Dict[str, Any]] = field(default_factory=list)
    summary: Dict[str, Any] = field(default_factory=dict)


def check_content(pages: List[PageCapture]) -> ContentQCResult:
    """Detect customer-visible content issues with minimal false positives."""
    global_dict = load_global_dictionary()
    site_dict = build_site_dictionary(pages)
    whitelist = global_dict | site_dict
    checker = _get_spellchecker(whitelist)

    all_findings: List[Finding] = []
    all_suggestions: List[Dict[str, Any]] = []
    categories: Dict[str, List[Dict[str, Any]]] = {
        "spelling": [],
        "placeholder": [],
        "copy_quality": [],
        "empty_elements": [],
    }

    titles_seen: Dict[str, int] = {}
    cta_labels: Dict[str, int] = {}

    for page in pages:
        if page.is_file_download or not page.html:
            continue

        soup = _parse_soup(page.html)
        if soup is None:
            continue

        visible_text = _extract_visible_text(soup)

        # Placeholder / TODO
        for finding in _check_placeholders(visible_text, page.url, soup):
            all_findings.append(finding)
            categories["placeholder"].append(_finding_entry(finding))

        # Repeated words
        for finding in _check_repeated_words(visible_text, page.url):
            all_findings.append(finding)
            categories["copy_quality"].append(_finding_entry(finding))

        # Empty / broken copy from DOM
        for finding in _check_dom_copy_quality(soup, page):
            all_findings.append(finding)
            cat = "empty_elements" if "empty" in finding.title.lower() else "copy_quality"
            categories[cat].append(_finding_entry(finding))

        # Spelling — grouped per page
        spelling_issues, low_suggestions = _check_spelling_grouped(
            visible_text, page.url, checker, whitelist
        )
        if spelling_issues:
            finding = _grouped_spelling_finding(page.url, spelling_issues)
            all_findings.append(finding)
            categories["spelling"].append(_finding_entry(finding))
        all_suggestions.extend(low_suggestions)

        # Track duplicate titles / CTAs across site
        title = (page.title or "").strip()
        if title:
            titles_seen[title] = titles_seen.get(title, 0) + 1
        for btn in soup.find_all(["button", "a"]):
            label = (btn.get_text(strip=True) or "")[:60]
            if label and len(label) > 2:
                cta_labels[label] = cta_labels.get(label, 0) + 1

    # Site-wide duplicate title (only if same title on 2+ pages)
    for title, count in titles_seen.items():
        if count >= 2 and title.lower() not in ("home", "untitled", "document"):
            f = Finding(
                type=FindingType.CONTENT,
                severity=Severity.LOW,
                title="Duplicated page title across site",
                description=f"Title '{title}' appears on {count} pages.",
                recommendation="Use unique, descriptive titles per page for SEO and UX.",
                evidence={"title": title, "count": count, "content_category": "copy_quality"},
                qc_priority="P2",
            )
            all_findings.append(f)
            categories["copy_quality"].append(_finding_entry(f))

    findings = all_findings[: QC_CONFIG.max_content_findings]
    summary = {
        "total": len(findings),
        "suggestion_count": len(all_suggestions),
        "needs_human_review": True,
        "by_page": len({f.page_url for f in findings if f.page_url}),
        "categories": categories,
        "suggestions": all_suggestions[:30],
    }
    return ContentQCResult(findings=findings, suggestions=all_suggestions, summary=summary)


def build_content_summary(result: ContentQCResult | List[Finding]) -> Dict[str, Any]:
    """Build content summary from ContentQCResult or legacy findings list."""
    if isinstance(result, ContentQCResult):
        return result.summary
    content = [f for f in result if f.type == FindingType.CONTENT]
    return {
        "total": len(content),
        "needs_human_review": True,
        "by_page": len({f.page_url for f in content if f.page_url}),
        "categories": {},
        "suggestions": [],
    }


def load_global_dictionary() -> Set[str]:
    """Load global dictionary from config/global_dictionary.txt."""
    global _GLOBAL_DICT
    if _GLOBAL_DICT is not None:
        return _GLOBAL_DICT

    words: Set[str] = set()
    paths = [
        BACKEND_DIR / "config" / "global_dictionary.txt",
        QC_CONFIG.global_dictionary_path,
        QC_CONFIG.content_dictionary_path,  # legacy fallback
    ]
    for path in paths:
        if path.is_file():
            words |= _read_dictionary_file(path)

    # Do not whitelist known typo keys — those must still be flagged
    _GLOBAL_DICT = words
    return words


def _read_dictionary_file(path: Path) -> Set[str]:
    out: Set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        out.add(line)
        out.add(line.lower())
    return out


def _get_spellchecker(whitelist: Set[str]):
    global _SPELLCHECKER
    if _SPELLCHECKER is not None:
        try:
            _SPELLCHECKER.word_frequency.load_words(list(whitelist))
        except Exception:  # noqa: BLE001
            pass
        return _SPELLCHECKER
    try:
        from spellchecker import SpellChecker  # type: ignore

        sc = SpellChecker()
        sc.word_frequency.load_words(list(whitelist))
        _SPELLCHECKER = sc
        return sc
    except Exception:  # noqa: BLE001
        return None


def _parse_soup(html: str):
    try:
        from bs4 import BeautifulSoup  # type: ignore

        return BeautifulSoup(html, "html.parser")
    except Exception:  # noqa: BLE001
        return None


def _extract_visible_text(soup) -> str:
    for tag in soup(["script", "style", "noscript", "code", "pre"]):
        tag.decompose()
    return soup.get_text(" ", strip=True)


def _should_skip_word(word: str, whitelist: Set[str]) -> bool:
    """Return True when a token must not be spell-checked."""
    if not word or len(word) < 3:
        return True
    lower = word.lower()
    if lower in whitelist or word in whitelist:
        return True
    if _URL_RE.search(word) or _EMAIL_RE.search(word):
        return True
    if _PHONE_RE.search(word) or _ARABIC_RE.search(word):
        return True
    if _SKU_RE.match(word):
        return True
    if any(c.isdigit() for c in word):
        return True
    # ALL-CAPS acronym (JWT, API, VoLTE)
    if word.isupper() and 2 <= len(word) <= 8:
        return True
    # CamelCase brand (UrbanPoint)
    if _CAMEL_BRAND_RE.match(word):
        return True
    return False


def _typo_confidence(word: str, suggestion: str, checker) -> str:
    """Return HIGH, MEDIUM, or LOW confidence for a spelling correction."""
    lower = word.lower()
    if lower in _KNOWN_TYPOS:
        return "HIGH"
    if not suggestion or suggestion.lower() == lower:
        return "LOW"

    dist = _edit_distance(lower, suggestion.lower())
    if dist > 3:
        return "LOW"

    try:
        freq = checker.word_frequency.get(suggestion.lower(), 0) if checker else 0
    except Exception:  # noqa: BLE001
        freq = 0

    if dist == 1 and freq > 0:
        return "HIGH"
    if dist <= 2 and freq > 0:
        return "MEDIUM"
    if dist <= 2:
        return "MEDIUM"
    return "LOW"


def _edit_distance(a: str, b: str) -> int:
    if len(a) < len(b):
        return _edit_distance(b, a)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a):
        curr = [i + 1]
        for j, cb in enumerate(b):
            curr.append(min(prev[j + 1] + 1, curr[j] + 1, prev[j] + (ca != cb)))
        prev = curr
    return prev[-1]


def _check_spelling_grouped(
    text: str,
    page_url: str,
    checker,
    whitelist: Set[str],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Return (HIGH/MEDIUM issues, LOW suggestions) for a page."""
    issues: List[Dict[str, Any]] = []
    suggestions: List[Dict[str, Any]] = []
    seen_words: Set[str] = set()

    words = _WORD_RE.findall(text)
    for word in words[:400]:
        lower = word.lower()
        if lower in seen_words:
            continue

        # Known typos always checked first (even if coincidentally in whitelist)
        if lower in _KNOWN_TYPOS:
            issues.append({
                "word": word,
                "suggestion": _KNOWN_TYPOS[lower].title() if word[0].isupper() else _KNOWN_TYPOS[lower],
                "confidence": "HIGH",
            })
            seen_words.add(lower)
            continue

        if _should_skip_word(word, whitelist):
            continue
        seen_words.add(lower)

        if not checker:
            continue

        try:
            if lower in checker:
                continue
            unknown = checker.unknown([word])
            if not unknown:
                continue
            suggestion = checker.correction(word)
        except Exception:  # noqa: BLE001
            continue

        confidence = _typo_confidence(word, suggestion, checker)
        entry = {
            "word": word,
            "suggestion": suggestion,
            "confidence": confidence,
            "page_url": page_url,
        }
        if confidence == "LOW":
            suggestions.append(entry)
        else:
            issues.append(entry)

        if len(issues) >= 8:
            break

    return issues, suggestions


def _grouped_spelling_finding(page_url: str, issues: List[Dict[str, Any]]) -> Finding:
    lines = [f"- {i['word']} → {i['suggestion']}" for i in issues[:10]]
    severity = Severity.MEDIUM if any(i["confidence"] == "HIGH" for i in issues) else Severity.LOW
    return Finding(
        type=FindingType.CONTENT,
        severity=severity,
        title="Possible spelling issues",
        description=f"{len(issues)} possible spelling issue(s) on page.\n" + "\n".join(lines),
        recommendation="Review visible copy — grouped for editorial review, not verified bugs.",
        page_url=page_url,
        evidence={
            "content_category": "spelling",
            "issues": issues,
            "count": len(issues),
        },
        qc_priority="P2",
    )


def _check_placeholders(text: str, page_url: str, soup) -> List[Finding]:
    findings: List[Finding] = []
    found: Set[str] = set()

    for pattern, label in _PLACEHOLDER_PATTERNS:
        match = pattern.search(text)
        if match and label not in found:
            found.add(label)
            findings.append(
                Finding(
                    type=FindingType.CONTENT,
                    severity=Severity.MEDIUM if label in ("TODO", "FIXME") else Severity.LOW,
                    title="Placeholder text found" if label != "TODO" else "Visible TODO in content",
                    description=f"Found '{match.group(0)}' in visible page text.",
                    recommendation="Replace placeholder or draft copy before production release.",
                    page_url=page_url,
                    evidence={"match": match.group(0), "content_category": "placeholder", "label": label},
                    qc_priority="P2",
                )
            )

    # HTML comments visible as text shouldn't happen; check data attributes
    for el in soup.find_all(string=re.compile(r"TODO|FIXME", re.I)):
        if el.parent and el.parent.name not in ("script", "style"):
            findings.append(
                Finding(
                    type=FindingType.CONTENT,
                    severity=Severity.MEDIUM,
                    title="Visible TODO in content",
                    description=f"TODO marker found: {str(el)[:80]}",
                    recommendation="Remove development TODO markers from customer-facing pages.",
                    page_url=page_url,
                    evidence={"content_category": "placeholder"},
                    qc_priority="P2",
                )
            )
            break

    return findings


def _check_repeated_words(text: str, page_url: str) -> List[Finding]:
    match = _REPEATED_WORD.search(text)
    if not match:
        return []
    word = match.group(1)
    if word.lower() in load_global_dictionary():
        return []
    return [
        Finding(
            type=FindingType.CONTENT,
            severity=Severity.LOW,
            title="Repeated word in visible text",
            description=f"Repeated word '{word}' detected.",
            recommendation="Review copy for grammar issues.",
            page_url=page_url,
            evidence={"word": word, "content_category": "copy_quality"},
            qc_priority="P2",
        )
    ]


def _check_dom_copy_quality(soup, page: PageCapture) -> List[Finding]:
    findings: List[Finding] = []

    title = (page.title or "").strip()
    if not title or title.lower() in ("untitled", "document"):
        findings.append(
            Finding(
                type=FindingType.CONTENT,
                severity=Severity.LOW,
                title="Missing or generic page title",
                description="Page has no meaningful document title.",
                recommendation="Add a descriptive page title.",
                page_url=page.url,
                evidence={"content_category": "copy_quality"},
                qc_priority="P2",
            )
        )

    for tag in ("h1", "h2", "h3"):
        for el in soup.find_all(tag):
            if not (el.get_text(strip=True) or "").strip():
                findings.append(
                    Finding(
                        type=FindingType.CONTENT,
                        severity=Severity.MEDIUM,
                        title="Empty heading element",
                        description=f"Empty <{tag}> found in page structure.",
                        recommendation="Add heading text or remove empty heading.",
                        page_url=page.url,
                        evidence={"tag": tag, "content_category": "empty_elements"},
                        qc_priority="P2",
                    )
                )
                break

    for btn in soup.find_all("button"):
        if not (btn.get_text(strip=True) or "").strip() and not btn.get("aria-label"):
            findings.append(
                Finding(
                    type=FindingType.CONTENT,
                    severity=Severity.MEDIUM,
                    title="Empty button label",
                    description="Button has no visible text or aria-label.",
                    recommendation="Add accessible button label.",
                    page_url=page.url,
                    evidence={"content_category": "empty_elements"},
                    qc_priority="P2",
                )
            )
            break

    return findings


def _finding_entry(finding: Finding) -> Dict[str, Any]:
    return {
        "title": finding.title,
        "page_url": finding.page_url,
        "category": (finding.evidence or {}).get("content_category", "copy_quality"),
        "description": finding.description[:200],
    }
