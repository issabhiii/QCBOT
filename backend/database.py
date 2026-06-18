"""SQLite-backed persistence for test runs and reports.

The store is intentionally small: each run is a row keyed by ``report_id`` with
the full report serialised as JSON. This keeps the MVP simple while leaving a
clear migration path to a relational schema (one table per entity) later.

A module-level lock serialises writes so the store is safe to use from
FastAPI's threadpool and background tasks.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from .config import DATABASE_PATH
from .logging_config import get_logger

logger = get_logger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    report_id     TEXT PRIMARY KEY,
    mode          TEXT NOT NULL,
    target        TEXT NOT NULL,
    status        TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    completed_at  TEXT,
    summary_json  TEXT,
    report_json   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reports_created_at ON reports (created_at);
"""


class ReportStore:
    """Thread-safe SQLite store for reports."""

    def __init__(self, db_path: Path = DATABASE_PATH) -> None:
        self._db_path = Path(db_path)
        self._lock = threading.Lock()
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Yield a connection that is always committed and closed.

        ``sqlite3``'s own ``with conn`` block manages the transaction but never
        closes the connection - on Windows that keeps the database file locked.
        This wrapper guarantees the handle is released after every operation.
        """
        conn = sqlite3.connect(self._db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(_SCHEMA)
        logger.debug("Report store initialised at %s", self._db_path)

    # ------------------------------------------------------------------ #
    def save(self, report: Dict[str, Any]) -> None:
        """Insert or update a report (idempotent upsert)."""
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO reports
                    (report_id, mode, target, status, created_at, completed_at,
                     summary_json, report_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(report_id) DO UPDATE SET
                    status=excluded.status,
                    completed_at=excluded.completed_at,
                    summary_json=excluded.summary_json,
                    report_json=excluded.report_json
                """,
                (
                    report["report_id"],
                    report["mode"],
                    report["target"],
                    report["status"],
                    report["created_at"],
                    report.get("completed_at"),
                    json.dumps(report.get("summary", {})),
                    json.dumps(report),
                ),
            )
        logger.debug("Saved report %s (status=%s)", report["report_id"], report["status"])

    def get(self, report_id: str) -> Optional[Dict[str, Any]]:
        """Fetch a single full report by id, or ``None`` if missing."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT report_json FROM reports WHERE report_id = ?", (report_id,)
            ).fetchone()
        if row is None:
            return None
        return json.loads(row["report_json"])

    def list_recent(self, limit: int = 50) -> List[Dict[str, Any]]:
        """List recent runs (lightweight metadata only)."""
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT report_id, mode, target, status, created_at, completed_at, summary_json
                FROM reports
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        results: List[Dict[str, Any]] = []
        for row in rows:
            results.append(
                {
                    "report_id": row["report_id"],
                    "mode": row["mode"],
                    "target": row["target"],
                    "status": row["status"],
                    "created_at": row["created_at"],
                    "completed_at": row["completed_at"],
                    "summary": json.loads(row["summary_json"]) if row["summary_json"] else {},
                }
            )
        return results

    def delete(self, report_id: str) -> bool:
        """Delete a report. Returns ``True`` if a row was removed."""
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM reports WHERE report_id = ?", (report_id,))
            return cur.rowcount > 0
