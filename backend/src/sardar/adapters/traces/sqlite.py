"""SQLite-backed TraceQuery (owner: Omi). Table ``spans`` (migrations/20_omi_01_evidence.sql)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from sardar.adapters.store.migrate import connect
from sardar.domain.types import Span

_COLS = "id, run_id, trace_id, span_id, parent_span_id, service, kind, status_code, attributes_json"


def _row(r: tuple) -> Span:
    *head, attrs = r
    return Span(*head, json.loads(attrs))


class SqliteTraceQuery:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = db_path

    def store_spans(self, spans: list[Span]) -> int:
        conn = connect(self.db_path)
        try:
            conn.execute("BEGIN")
            conn.executemany(
                f"INSERT OR REPLACE INTO spans({_COLS}) VALUES (?,?,?,?,?,?,?,?,?)",
                [
                    (
                        s.id,
                        s.run_id,
                        s.trace_id,
                        s.span_id,
                        s.parent_span_id,
                        s.service,
                        s.kind,
                        s.status_code,
                        json.dumps(s.attributes, default=str),
                    )
                    for s in spans
                ],
            )
            conn.execute("COMMIT")
        finally:
            conn.close()
        return len(spans)

    def _query(self, sql: str, args: tuple) -> list[Span]:
        conn = connect(self.db_path)
        try:
            return [_row(r) for r in conn.execute(f"SELECT {_COLS} FROM spans {sql}", args)]
        finally:
            conn.close()

    def get(self, run_id: str | None, span_id: str) -> Span | None:
        if run_id:
            rows = self._query("WHERE run_id = ? AND id = ?", (run_id, span_id))
        else:
            rows = self._query("WHERE id = ? ORDER BY rowid DESC LIMIT 1", (span_id,))
        return rows[0] if rows else None

    def trace(self, run_id: str, trace_id: str) -> list[Span]:
        return self._query("WHERE run_id = ? AND trace_id = ? ORDER BY rowid", (run_id, trace_id))

    def search(
        self,
        run_id: str,
        start: datetime,
        end: datetime,
        *,
        status: str | None = None,
        service: str | None = None,
    ) -> list[Span]:
        # spans are stored per run; the run is the incident window
        sql, args = "WHERE run_id = ?", [run_id]
        if status:
            sql += " AND status_code = ?"
            args.append(status.upper())
        if service:
            sql += " AND service = ?"
            args.append(service)
        return self._query(sql + " ORDER BY rowid", tuple(args))

    def describe_query(self, **kw) -> str:
        parts = " AND ".join(f"{k} = {v!r}" for k, v in sorted(kw.items()) if v is not None)
        return "SELECT * FROM spans" + (f" WHERE {parts}" if parts else "")
