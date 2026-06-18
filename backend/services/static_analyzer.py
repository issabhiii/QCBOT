"""Static source-code analysis (GitHub mode only).

The analyzer is deterministic and offline:

* **Python** files are parsed with the standard-library :mod:`ast` module to find
  unused local variables/imports and unreachable (dead) code.
* **JS/TS/JSX/TSX/Vue/Svelte** files are analysed with carefully scoped regular
  expressions for missing ``alt`` attributes, inputs without labels, duplicate
  React keys and obvious code smells.
* **All** text files are scanned line-by-line for ``TODO``/``FIXME`` comments and
  hard-coded secrets.

Every issue is returned as a :class:`~backend.models.Finding` with a file path
and (where known) a line number, exactly as required by the spec.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

from ..config import STATIC_CONFIG
from ..logging_config import get_logger
from ..models import Finding, FindingType, Severity

logger = get_logger(__name__)


# --------------------------------------------------------------------------- #
# Regex patterns (compiled once)
# --------------------------------------------------------------------------- #
_TODO_RE = re.compile(r"(?://|#|/\*|\*|<!--)\s*(TODO|FIXME|HACK|XXX)\b[:\s]?(.*)", re.IGNORECASE)

# Common secret signatures. Placeholders are filtered separately.
_SECRET_PATTERNS: Tuple[Tuple[str, re.Pattern], ...] = (
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b")),
    ("Private key block", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----")),
    (
        "Hardcoded credential",
        re.compile(
            r"""(?ix)
            \b(?:api[_-]?key|apikey|secret|secret[_-]?key|access[_-]?token|
                auth[_-]?token|password|passwd|client[_-]?secret)\b
            \s*[:=]\s*
            ['"]([^'"]{8,})['"]
            """
        ),
    ),
)

# Tokens that mark a value as a non-secret placeholder / safe reference.
_PLACEHOLDER_TOKENS = (
    "process.env",
    "os.environ",
    "os.getenv",
    "import.meta.env",
    "your_",
    "example",
    "changeme",
    "placeholder",
    "xxx",
    "<",
    "{{",
    "${",
    "dummy",
    "test",
    "sample",
    "redacted",
)

# JSX <img ...> without an alt attribute (handles self-closing and multi-line).
_IMG_TAG_RE = re.compile(r"<img\b[^>]*?/?>", re.IGNORECASE | re.DOTALL)
_ALT_ATTR_RE = re.compile(r"\balt\s*=", re.IGNORECASE)

# JSX/HTML <input>/<select>/<textarea> elements (for label detection).
_FORM_FIELD_RE = re.compile(r"<(input|select|textarea)\b[^>]*?/?>", re.IGNORECASE | re.DOTALL)
_LABEL_ATTR_RE = re.compile(
    r"\b(aria-label|aria-labelledby|id|title|placeholder)\s*=", re.IGNORECASE
)
_HIDDEN_INPUT_RE = re.compile(r'type\s*=\s*["\']hidden["\']', re.IGNORECASE)


# --------------------------------------------------------------------------- #
# File discovery
# --------------------------------------------------------------------------- #
def iter_source_files(root: Path) -> Iterable[Path]:
    """Yield analysable source files, skipping ignored directories."""
    root = Path(root)
    extensions = STATIC_CONFIG.web_extensions | STATIC_CONFIG.python_extensions
    for path in root.rglob("*"):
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


def _read_text(path: Path) -> Optional[str]:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        logger.debug("Unable to read %s: %s", path, exc)
        return None


def _rel(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root)).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")


def _looks_like_placeholder(value: str, line: str) -> bool:
    lowered = (value + " " + line).lower()
    return any(token in lowered for token in _PLACEHOLDER_TOKENS)


# --------------------------------------------------------------------------- #
# Generic (all files): TODO comments + secrets
# --------------------------------------------------------------------------- #
def _scan_generic(text: str, rel_path: str) -> List[Finding]:
    findings: List[Finding] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        todo_match = _TODO_RE.search(line)
        if todo_match:
            keyword = todo_match.group(1).upper()
            findings.append(
                Finding(
                    type=FindingType.STATIC_CODE,
                    severity=Severity.LOW,
                    title=f"{keyword} comment",
                    description=f"Unresolved {keyword} comment found in source.",
                    recommendation="Resolve or track the comment in an issue tracker.",
                    file=rel_path,
                    line=lineno,
                    evidence={"snippet": line.strip()[:200]},
                )
            )

        for label, pattern in _SECRET_PATTERNS:
            match = pattern.search(line)
            if not match:
                continue
            captured = match.group(1) if match.groups() else match.group(0)
            if _looks_like_placeholder(captured, line):
                continue
            findings.append(
                Finding(
                    type=FindingType.STATIC_CODE,
                    severity=Severity.CRITICAL,
                    title="Possible hardcoded secret",
                    description=f"{label} appears to be hard-coded in source.",
                    recommendation="Move secrets to environment variables or a secret manager.",
                    file=rel_path,
                    line=lineno,
                    evidence={"kind": label, "snippet": _redact(line.strip())},
                )
            )
    return findings


def _redact(line: str) -> str:
    """Mask long literal values so secrets are not echoed back into reports."""
    def _mask(match: "re.Match") -> str:
        value = match.group(0)
        if len(value) <= 4:
            return value
        return value[:2] + "*" * (len(value) - 4) + value[-2:]

    return re.sub(r"[A-Za-z0-9_\-]{8,}", _mask, line)[:200]


# --------------------------------------------------------------------------- #
# JS/TS/JSX heuristics
# --------------------------------------------------------------------------- #
def _line_of_offset(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _scan_web(text: str, rel_path: str) -> List[Finding]:
    findings: List[Finding] = []

    # Missing alt attributes on images.
    for match in _IMG_TAG_RE.finditer(text):
        tag = match.group(0)
        if not _ALT_ATTR_RE.search(tag):
            findings.append(
                Finding(
                    type=FindingType.STATIC_CODE,
                    severity=Severity.HIGH,
                    title="Missing alt attribute on image",
                    description="An <img> element has no alt attribute, hurting accessibility.",
                    recommendation='Add a descriptive alt="" (empty for decorative images).',
                    file=rel_path,
                    line=_line_of_offset(text, match.start()),
                    evidence={"snippet": tag.strip()[:200]},
                )
            )

    # Form fields without an accessible label.
    for match in _FORM_FIELD_RE.finditer(text):
        tag = match.group(0)
        if _HIDDEN_INPUT_RE.search(tag):
            continue
        if not _LABEL_ATTR_RE.search(tag):
            findings.append(
                Finding(
                    type=FindingType.STATIC_CODE,
                    severity=Severity.HIGH,
                    title="Missing form label",
                    description="A form field has no id/aria-label/placeholder for accessibility.",
                    recommendation="Associate a <label> or add an aria-label to the control.",
                    file=rel_path,
                    line=_line_of_offset(text, match.start()),
                    evidence={"snippet": tag.strip()[:200]},
                )
            )

    findings.extend(_scan_duplicate_keys(text, rel_path))
    return findings


def _scan_duplicate_keys(text: str, rel_path: str) -> List[Finding]:
    """Detect duplicate static React ``key`` props within a single file.

    This is a heuristic: it flags repeated literal key values which frequently
    indicate copy-paste bugs causing React reconciliation warnings.
    """
    findings: List[Finding] = []
    key_re = re.compile(r"""key\s*=\s*["']([^"'{}]+)["']""")
    seen: Dict[str, int] = {}
    duplicates: Set[str] = set()
    first_line: Dict[str, int] = {}
    for match in key_re.finditer(text):
        value = match.group(1)
        line = _line_of_offset(text, match.start())
        seen[value] = seen.get(value, 0) + 1
        first_line.setdefault(value, line)
        if seen[value] > 1:
            duplicates.add(value)
    for value in duplicates:
        findings.append(
            Finding(
                type=FindingType.STATIC_CODE,
                severity=Severity.MEDIUM,
                title="Duplicate React key",
                description=f'Static key="{value}" is used more than once in the same file.',
                recommendation="Use stable, unique keys (e.g. item id) for list children.",
                file=rel_path,
                line=first_line[value],
                evidence={"key": value, "occurrences": seen[value]},
            )
        )
    return findings


# --------------------------------------------------------------------------- #
# Python AST analysis
# --------------------------------------------------------------------------- #
class _PyAnalyzer(ast.NodeVisitor):
    """Collect unused-name and dead-code findings from a Python module."""

    def __init__(self, rel_path: str) -> None:
        self.rel_path = rel_path
        self.findings: List[Finding] = []

    # --- dead code: statements after a terminating statement ------------- #
    def _check_unreachable(self, body: List[ast.stmt]) -> None:
        terminated = False
        for stmt in body:
            if terminated:
                self.findings.append(
                    Finding(
                        type=FindingType.STATIC_CODE,
                        severity=Severity.MEDIUM,
                        title="Unreachable (dead) code",
                        description="Statement appears after a return/raise/break/continue.",
                        recommendation="Remove the unreachable statement or fix control flow.",
                        file=self.rel_path,
                        line=getattr(stmt, "lineno", None),
                    )
                )
                terminated = True  # only report the first dead statement per block
                break
            if isinstance(stmt, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
                terminated = True

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:  # noqa: N802
        self._check_unreachable(node.body)
        self._check_unused_locals(node)
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:  # noqa: N802
        self._check_unreachable(node.body)
        self._check_unused_locals(node)
        self.generic_visit(node)

    def _check_unused_locals(self, func: ast.AST) -> None:
        assigned: Dict[str, int] = {}
        used: Set[str] = set()

        for child in ast.walk(func):
            if isinstance(child, ast.Name):
                if isinstance(child.ctx, ast.Store):
                    assigned.setdefault(child.id, child.lineno)
                elif isinstance(child.ctx, ast.Load):
                    used.add(child.id)

        for name, lineno in assigned.items():
            if name == "_" or name.startswith("_"):
                continue
            if name not in used:
                self.findings.append(
                    Finding(
                        type=FindingType.STATIC_CODE,
                        severity=Severity.LOW,
                        title="Unused variable",
                        description=f"Local variable '{name}' is assigned but never used.",
                        recommendation="Remove the unused assignment or prefix with '_'.",
                        file=self.rel_path,
                        line=lineno,
                        evidence={"name": name},
                    )
                )


def _scan_python(text: str, rel_path: str) -> List[Finding]:
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [
            Finding(
                type=FindingType.STATIC_CODE,
                severity=Severity.HIGH,
                title="Python syntax error",
                description=f"File failed to parse: {exc.msg}",
                recommendation="Fix the syntax error.",
                file=rel_path,
                line=exc.lineno,
            )
        ]
    analyzer = _PyAnalyzer(rel_path)
    analyzer.visit(tree)
    findings = analyzer.findings
    findings.extend(_scan_unused_imports(tree, rel_path))
    return findings


def _scan_unused_imports(tree: ast.AST, rel_path: str) -> List[Finding]:
    imported: Dict[str, int] = {}
    used: Set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = (alias.asname or alias.name).split(".")[0]
                imported.setdefault(name, node.lineno)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "*":
                    continue
                name = alias.asname or alias.name
                imported.setdefault(name, node.lineno)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            used.add(node.id)
        elif isinstance(node, ast.Attribute):
            # Capture the root of attribute access chains.
            root = node
            while isinstance(root, ast.Attribute):
                root = root.value
            if isinstance(root, ast.Name):
                used.add(root.id)

    findings: List[Finding] = []
    for name, lineno in imported.items():
        if name not in used:
            findings.append(
                Finding(
                    type=FindingType.STATIC_CODE,
                    severity=Severity.LOW,
                    title="Unused import",
                    description=f"Import '{name}' is never used.",
                    recommendation="Remove the unused import.",
                    file=rel_path,
                    line=lineno,
                    evidence={"name": name},
                )
            )
    return findings


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def analyze_repository(root: Path | str) -> List[Finding]:
    """Run all static checks across a repository tree.

    Args:
        root: Path to the repository root.

    Returns:
        A list of findings with file paths and line numbers.
    """
    root_path = Path(root)
    findings: List[Finding] = []
    file_count = 0

    for path in iter_source_files(root_path):
        text = _read_text(path)
        if text is None:
            continue
        file_count += 1
        rel = _rel(path, root_path)

        findings.extend(_scan_generic(text, rel))
        suffix = path.suffix.lower()
        if suffix in STATIC_CONFIG.python_extensions:
            findings.extend(_scan_python(text, rel))
        elif suffix in STATIC_CONFIG.web_extensions:
            findings.extend(_scan_web(text, rel))

    logger.info("Static analysis scanned %d files, %d findings", file_count, len(findings))
    return findings
