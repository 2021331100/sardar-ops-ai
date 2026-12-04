"""Evidence repository (owner: Omi): one entry point over the log, span and change tables.

``ingest_evidence`` is what the scenario loader calls after it creates a run: it passes
the fixture (or OTLP) payload through the ACLs and stores the result. ``open_record``
serves ``GET /evidence/{kind}/{id}``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sardar.adapters.changes.acl import normalise_changes, searched_sources
from sardar.adapters.changes.sqlite import SqliteChangeSource
from sardar.adapters.logs.acl import normalise_logs
from sardar.adapters.logs.sqlite import SqliteLogQuery
from sardar.adapters.traces.acl import normalise_spans
from sardar.adapters.traces.sqlite import SqliteTraceQuery
from sardar.domain.types import ChangeEvent, LogLine, Span


class EvidenceRepo:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = db_path
        self.logs = SqliteLogQuery(db_path)
        self.traces = SqliteTraceQuery(db_path)

    def changes(self, run_id: str | None = None) -> SqliteChangeSource:
        return SqliteChangeSource(self.db_path, run_id)

    def ingest(self, run_id: str, data: dict[str, Any]) -> dict[str, int]:
        logs = [LogLine(**r) for r in normalise_logs(data, run_id)]
        spans = [Span(**r) for r in normalise_spans(data, run_id)]
        changes = [ChangeEvent(**r) for r in normalise_changes(data, run_id)]
        return {
            "log_lines": self.logs.store_logs(logs),
            "spans": self.traces.store_spans(spans),
            "change_events": self.changes().store_changes(run_id, changes, searched_sources(data)),
        }

    def open_record(self, kind: str, record_id: str, run_id: str | None = None) -> tuple[Any, str] | None:
        """The stored record and the query that finds it, or None if no such record exists."""
        if kind == "log":
            rec = self.logs.get(run_id, record_id)
            query = self.logs.describe_query(id=record_id, run_id=run_id)
        elif kind == "span":
            rec = self.traces.get(run_id, record_id)
            query = self.traces.describe_query(id=record_id, run_id=run_id)
        elif kind == "change":
            rec = self.changes().get(run_id, record_id)
            query = f"SELECT * FROM change_events WHERE id = {record_id!r}" + (
                f" AND run_id = {run_id!r}" if run_id else ""
            )
        else:
            return None
        return (rec, query) if rec is not None else None


def ingest_evidence(db_path: str | Path, run_id: str, data: dict[str, Any]) -> dict[str, int]:
    """Store a run's logs, spans and change events. Returns the counts written."""
    return EvidenceRepo(db_path).ingest(run_id, data)
