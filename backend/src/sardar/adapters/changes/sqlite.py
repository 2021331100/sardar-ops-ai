"""SQLite-backed ChangeEventSource (owner: Omi). Table ``change_events`` (migrations/20_omi_01_evidence.sql).

The whole ``ChangeEvent`` is kept as JSON (``doc_json``) with a few indexed columns, so
nothing the ACL produced is lost, including the raw record.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from sardar.adapters.store.migrate import connect
from sardar.domain.codec import from_dict, iso, to_jsonable
from sardar.domain.types import ChangeEvent


class SqliteChangeSource:
    def __init__(self, db_path: str | Path, run_id: str | None = None) -> None:
        self.db_path = db_path
        self.run_id = run_id  # searched_sources() answers for this run

    def store_changes(self, run_id: str, changes: list[ChangeEvent], sources: list[str]) -> int:
        conn = connect(self.db_path)
        try:
            conn.execute("BEGIN")
            conn.executemany(
                "INSERT OR REPLACE INTO change_events(run_id, id, source, at, path, sha, doc_json) "
                "VALUES (?,?,?,?,?,?,?)",
                [
                    (
                        run_id,
                        c.id,
                        c.source,
                        iso(c.synced_at or c.at) if (c.synced_at or c.at) else None,
                        c.path,
                        c.sha,
                        json.dumps(to_jsonable(c)),
                    )
                    for c in changes
                ],
            )
            conn.execute(
                "INSERT OR REPLACE INTO run_sources(run_id, sources_json) VALUES (?, ?)",
                (run_id, json.dumps(sources)),
            )
            conn.execute("COMMIT")
        finally:
            conn.close()
        return len(changes)

    def _query(self, sql: str, args: tuple) -> list[ChangeEvent]:
        conn = connect(self.db_path)
        try:
            return [
                from_dict(ChangeEvent, json.loads(r[0]))
                for r in conn.execute(f"SELECT doc_json FROM change_events {sql}", args)
            ]
        finally:
            conn.close()

    def list_changes(
        self, run_id: str, start: datetime, end: datetime, sources: list[str] | None = None
    ) -> list[ChangeEvent]:
        # changes after `end` are returned too: ranking rules them out with a reason
        self._last_run = run_id  # searched_sources() then answers for the run just queried
        rows = self._query(
            "WHERE run_id = ? AND (at IS NULL OR at >= ?) ORDER BY at, id", (run_id, iso(start))
        )
        return [c for c in rows if not sources or c.source in sources]

    def all_for_run(self, run_id: str) -> list[ChangeEvent]:
        return self._query("WHERE run_id = ? ORDER BY at, id", (run_id,))

    def get(self, run_id: str | None, change_id: str) -> ChangeEvent | None:
        if run_id:
            rows = self._query("WHERE run_id = ? AND id = ?", (run_id, change_id))
        else:
            rows = self._query("WHERE id = ? ORDER BY rowid DESC LIMIT 1", (change_id,))
        return rows[0] if rows else None

    def revisions(self, path: str, run_id: str | None = None) -> list[ChangeEvent]:
        if run_id:
            return self._query("WHERE path = ? AND run_id = ? ORDER BY at, id", (path, run_id))
        return self._query("WHERE path = ? ORDER BY at, id", (path,))

    def searched_sources(self) -> list[str]:
        run_id = self.run_id or getattr(self, "_last_run", None)
        if run_id is None:
            return []
        conn = connect(self.db_path)
        try:
            row = conn.execute("SELECT sources_json FROM run_sources WHERE run_id = ?", (run_id,)).fetchone()
        finally:
            conn.close()
        return json.loads(row[0]) if row else []
