"""Agent 4 - Static Code Analysis Agent (GitHub mode only).

A thin orchestration layer over :mod:`backend.services.static_analyzer`. It
runs the deterministic, AST/heuristic-based source analysis and returns
findings annotated with file paths and line numbers.
"""

from __future__ import annotations

from pathlib import Path
from typing import List

from ..logging_config import get_logger
from ..models import Finding
from ..services import static_analyzer

logger = get_logger(__name__)


class StaticAnalysisAgent:
    """Run static code analysis over a local repository."""

    def run(self, repo_path: Path | str) -> List[Finding]:
        root = Path(repo_path)
        if not root.exists():
            logger.warning("Static analysis skipped; path missing: %s", root)
            return []
        findings = static_analyzer.analyze_repository(root)
        from ..services.event_bus import emit_scan_event

        emit_scan_event(
            "code_analysis",
            f"Static analysis complete — {len(findings)} issues",
            {"findings_count": len(findings)},
        )
        logger.info("Static analysis agent produced %d findings", len(findings))
        return findings
