"""Agent 5 - Reporting Agent.

Takes a fully-populated :class:`~backend.models.Report` and renders both the
machine-readable JSON and the executive-friendly HTML report, then persists the
report to the SQLite store.
"""

from __future__ import annotations

from typing import Optional

from ..database import ReportStore
from ..logging_config import get_logger
from ..models import Report
from ..services.report_generator import ReportGenerator

logger = get_logger(__name__)


class ReportingAgent:
    """Produce report artefacts and persist them."""

    def __init__(
        self,
        generator: Optional[ReportGenerator] = None,
        store: Optional[ReportStore] = None,
    ) -> None:
        self._generator = generator or ReportGenerator()
        self._store = store or ReportStore()

    def finalize(self, report: Report) -> Report:
        """Render artefacts, persist, and return the report."""
        self._generator.generate(report)
        self._store.save(report.to_dict())
        logger.info(
            "Report %s finalised: %d unique findings (%d raw observations, %d suppressed)",
            report.report_id,
            len(report.findings),
            report.raw_observation_count or len(report.findings),
            report.suppressed_duplicate_count,
        )
        return report
