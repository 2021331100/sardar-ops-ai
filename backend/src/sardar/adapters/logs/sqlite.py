"""SQLite-backed LogQuery (owner: Omi). Table ``log_lines`` (migrations/20_omi_01_evidence.sql).

Ingest writes with ``store_logs``; the worker and both API instances read through
``search`` / ``get``. Every call opens its own short connection (WAL), as the core store does.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from sardar.adapters.store.migrate import connect
from sardar.domain.codec import iso, parse_dt
from sardar.domain.types import LogLine

_COLS = "id, run_id, ts, service, level, message, trace_id, attrs_json"


def _row(r: tuple) -> LogLine:
    id_, run_id, ts, service, level, message, trace_id, attrs = r
    return LogLine(
        id_,
        run_id,
        parse_dt(ts) if ts else None,
        service or "",
        level or "",
        message,
        trace_id,
        json.loads(attrs),
    )


class SqliteLogQuery:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = db_path

    def store_logs(self, lines: list[LogLine]) -> int:
        conn = connect(self.db_path)
        try:
            conn.execute("BEGIN")
            conn.executemany(
                f"INSERT OR REPLACE INTO log_lines({_COLS}) VALUES (?,?,?,?,?,?,?,?)",
                [
                    (
                        x.id,
                        x.run_id,
                        iso(x.ts) if x.ts else None,
                        x.service,
                        x.level,
                        x.message,
                        x.trace_id,
                        json.dumps(x.attrs, default=str),
                    )
                    for x in lines
                ],
            )
            conn.execute("COMMIT")
        finally:
            conn.close()
        return len(lines)

    def _query(self, sql: str, args: tuple) -> list[LogLine]:
        conn = connect(self.db_path)
        try:
            return [_row(r) for r in conn.execute(f"SELECT {_COLS} FROM log_lines {sql}", args)]
        finally:
            conn.close()

    def get(self, run_id: str | None, log_id: str) -> LogLine | None:
        if run_id:
            rows = self._query("WHERE run_id = ? AND id = ?", (run_id, log_id))
        else:
            rows = self._query("WHERE id = ? ORDER BY rowid DESC LIMIT 1", (log_id,))
        return rows[0] if rows else None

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
        sql, args = (
            "WHERE run_id = ? AND (ts IS NULL OR (ts >= ? AND ts <= ?))",
            [run_id, iso(start), iso(end)],
        )
        if service:
            sql += " AND service = ?"
            args.append(service)
        if trace_id:
            sql += " AND trace_id = ?"
            args.append(trace_id)
        rows = self._query(sql + " ORDER BY ts, id", tuple(args))
        if request_id:
            rows = [x for x in rows if x.attrs.get("request_id") == request_id]
        return rows

    def describe_query(self, **kw) -> str:
        parts = " AND ".join(f"{k} = {v!r}" for k, v in sorted(kw.items()) if v is not None)
        return "SELECT * FROM log_lines" + (f" WHERE {parts}" if parts else "")
