"""Agent 6 - Source Attribution Agent.

Post-processing agent that enriches findings with likely source file, line,
component, confidence score, root cause, and suggested fix by searching the
cloned repository. Invoked in GitHub mode (and any run where a local repo path
is available).
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from ..logging_config import get_logger
from ..models import Finding, RepoAnalysis
from ..services import source_attribution

logger = get_logger(__name__)


class AttributionAgent:
    """Enrich findings with source attribution and fix recommendations."""

    def enrich(
        self,
        findings: List[Finding],
        repo_path: Path | str,
        repo_analysis: Optional[RepoAnalysis] = None,
    ) -> List[Finding]:
        return source_attribution.enrich_findings(findings, repo_path, repo_analysis)
