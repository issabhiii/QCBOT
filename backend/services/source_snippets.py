"""Source snippet extraction for GitHub mode workspace code viewer."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

from ..models import Finding


def build_source_cache(findings: List[Finding], repo_path: str) -> Dict[str, str]:
    """Cache source file contents referenced by findings."""
    root = Path(repo_path)
    cache: Dict[str, str] = {}
    files = {f.likely_file or f.file for f in findings if f.likely_file or f.file}
    for rel in files:
        if not rel:
            continue
        safe = _safe_path(root, rel)
        if safe and safe.is_file():
            try:
                cache[rel.replace("\\", "/")] = safe.read_text(encoding="utf-8", errors="replace")
            except OSError:
                pass
    return cache


def read_source_file(
    repo_path: Optional[str],
    source_cache: Dict[str, str],
    file_path: str,
) -> Optional[str]:
    """Read a source file from cache or disk with path-traversal protection."""
    normalized = file_path.replace("\\", "/").lstrip("/")
    if normalized in source_cache:
        return source_cache[normalized]

    if not repo_path:
        return None

    root = Path(repo_path)
    safe = _safe_path(root, normalized)
    if safe and safe.is_file():
        try:
            return safe.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
    return None


def snippet_for_finding(
    finding: Finding,
    source_cache: Dict[str, str],
    context_lines: int = 8,
) -> Optional[Dict[str, object]]:
    """Build a source snippet dict for a finding."""
    rel = finding.likely_file or finding.file
    if not rel or rel not in source_cache:
        return None
    text = source_cache[rel]
    lines = text.splitlines()
    line_no = finding.likely_line or finding.line or 1
    start = max(1, line_no - context_lines)
    end = min(len(lines), line_no + context_lines)
    return {
        "file": rel,
        "start_line": start,
        "end_line": end,
        "highlight_line": line_no,
        "code": "\n".join(lines[start - 1 : end]),
    }


def _safe_path(root: Path, rel: str) -> Optional[Path]:
    try:
        candidate = (root / rel).resolve()
        root_resolved = root.resolve()
        if root_resolved in candidate.parents or candidate == root_resolved:
            return candidate
    except (OSError, ValueError):
        pass
    return None
