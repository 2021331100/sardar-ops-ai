"""Fixture-backed LogQuery (owner: Omi): serves log lines normalised by the log ACL."""

from __future__ import annotations

from datetime import datetime

from sardar.adapters.logs.acl import normalise_logs
from sardar.domain.types import LogLine


class FixtureLogQuery:
    def __init__(self) -> None:
        self._runs: dict[str, list[LogLine]] = {}

    def load(self, run_id: str, data: dict) -> list[LogLine]:
        lines = [LogLine(**rec) for rec in normalise_logs(data, run_id)]
        self._runs[run_id] = lines
        return lines

    def get(self, run_id: str, log_id: str) -> LogLine | None:
        return next((x for x in self._runs.get(run_id, []) if x.id == log_id), None)

    def search(
        self,
        run_id: str,
        start: datetime,
        end: datetime,
        *,
        service: str | None = None,
        trace_id: str | None = None,
        request_id: str | None = None,
    ) -> list[LogLine]:
        out = []
        for line in self._runs.get(run_id, []):
            if line.ts is not None and not (start <= line.ts <= end):
                continue
            if service and line.service != service:
                continue
            if trace_id and line.trace_id != trace_id:
                continue
            if request_id and line.attrs.get("request_id") != request_id:
                continue
            out.append(line)
        return out

    def describe_query(self, **kw) -> str:
        parts = " ".join(f"{k}={v}" for k, v in sorted(kw.items()) if v is not None)
        return f"fixture log_lines {parts}".strip()
