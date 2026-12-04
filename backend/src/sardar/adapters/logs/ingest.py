"""Replay hand-off for logs (owner: Omi): ``store_logs(run, records)``.

Milon's replay (``adapters/ingest/replay.py``) imports this by name. ``records`` is either
the fixture's ``log_lines`` or OTLP ``resourceLogs`` (a list, or the whole ``{"resourceLogs":
[...]}`` payload). Both pass through the same ACL as everything else, into the evidence store.
"""

from __future__ import annotations

from typing import Any

from sardar.adapters.logs.acl import normalise_logs
from sardar.adapters.logs.sqlite import SqliteLogQuery
from sardar.app.config import settings
from sardar.domain.types import LogLine, ScenarioRun


def as_payload(records: Any) -> dict:
    if isinstance(records, dict):
        return {"otlp": {"logs": records}} if "resourceLogs" in records else {"log_lines": [records]}
    rows = [r for r in records or [] if isinstance(r, dict)]
    if rows and ("scopeLogs" in rows[0] or "resource" in rows[0]):
        return {"otlp": {"logs": {"resourceLogs": rows}}}
    return {"log_lines": rows}


def store_logs(run: ScenarioRun, records: Any, db_path=None) -> int:
    lines = [LogLine(**r) for r in normalise_logs(as_payload(records), run.id)]
    return SqliteLogQuery(db_path or settings().db_path).store_logs(lines)
