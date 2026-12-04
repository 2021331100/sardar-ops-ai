"""Fixture-backed TraceQuery (owner: Omi): serves spans normalised by the span ACL."""

from __future__ import annotations

from datetime import datetime

from sardar.adapters.traces.acl import normalise_spans
from sardar.domain.types import Span


class FixtureTraceQuery:
    def __init__(self) -> None:
        self._runs: dict[str, list[Span]] = {}

    def load(self, run_id: str, data: dict) -> list[Span]:
        spans = [Span(**rec) for rec in normalise_spans(data, run_id)]
        self._runs[run_id] = spans
        return spans

    def get(self, run_id: str, span_id: str) -> Span | None:
        return next((s for s in self._runs.get(run_id, []) if s.id == span_id), None)

    def trace(self, run_id: str, trace_id: str) -> list[Span]:
        return [s for s in self._runs.get(run_id, []) if s.trace_id == trace_id]

    def search(
        self,
        run_id: str,
        start: datetime,
        end: datetime,
        *,
        status: str | None = None,
        service: str | None = None,
    ) -> list[Span]:
        # fixture spans carry no timestamps of their own: the whole run is the incident window
        return [
            s
            for s in self._runs.get(run_id, [])
            if (status is None or s.status_code == status.upper())
            and (service is None or s.service == service)
        ]

    def describe_query(self, **kw) -> str:
        parts = " ".join(f"{k}={v}" for k, v in sorted(kw.items()) if v is not None)
        return f"fixture spans {parts}".strip()
