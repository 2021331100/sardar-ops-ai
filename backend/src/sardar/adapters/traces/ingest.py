"""Replay hand-off for spans (owner: Omi): ``store_spans(run, records)``.

Milon's replay imports this by name. ``records`` is either the fixture's ``trace_spans``
or OTLP ``resourceSpans`` (a list, or the whole ``{"resourceSpans": [...]}`` payload).
"""

from __future__ import annotations

from typing import Any

from sardar.adapters.traces.acl import normalise_spans
from sardar.adapters.traces.sqlite import SqliteTraceQuery
from sardar.app.config import settings
from sardar.domain.types import ScenarioRun, Span


def as_payload(records: Any) -> dict:
    if isinstance(records, dict):
        return {"otlp": {"traces": records}} if "resourceSpans" in records else {"trace_spans": [records]}
    rows = [r for r in records or [] if isinstance(r, dict)]
    if rows and ("scopeSpans" in rows[0] or "resource" in rows[0]):
        return {"otlp": {"traces": {"resourceSpans": rows}}}
    return {"trace_spans": rows}


def store_spans(run: ScenarioRun, records: Any, db_path=None) -> int:
    spans = [Span(**r) for r in normalise_spans(as_payload(records), run.id)]
    return SqliteTraceQuery(db_path or settings().db_path).store_spans(spans)
