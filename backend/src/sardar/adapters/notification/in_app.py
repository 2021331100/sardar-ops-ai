"""In-app notifications: the inbox the UI reads (CONTRACTS `Notification` port). Owner: Ebratul.

Same SQLite file as the event store. `notify` is idempotent per event (event_id is unique), so the relay
may deliver an event twice without a second notice.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from sardar.adapters.store.migrate import connect
from sardar.domain.remediation.notifications import Notice

_COLS = "id, event_id, seq, incident_id, type, level, title, body, actor, at, link, read_at, read_by"


class InAppNotifier:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = connect(self.db_path)
        try:
            yield conn
        finally:
            conn.close()

    def notify(self, notice: Notice) -> None:
        d = asdict(notice)
        with self._conn() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO notifications (event_id, seq, incident_id, type, level, title, body, actor, "
                "at, link) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (d["event_id"], d["seq"], d["incident_id"], d["type"], d["level"], d["title"], d["body"],
                 d["actor"], d["at"], d["link"]))
            conn.commit()

    def list(self, *, unread: bool = False, incident_id: str | None = None, limit: int = 50) -> list[dict]:
        where, args = [], []
        if unread:
            where.append("read_at IS NULL")
        if incident_id:
            where.append("incident_id = ?")
            args.append(incident_id)
        sql = f"SELECT {_COLS} FROM notifications" + (f" WHERE {' AND '.join(where)}" if where else "")
        with self._conn() as conn:
            rows = conn.execute(sql + " ORDER BY id DESC LIMIT ?", (*args, max(1, min(limit, 200)))).fetchall()
        return [dict(zip(_COLS.split(", "), r, strict=True)) for r in rows]

    def unread_count(self) -> dict[str, int]:
        with self._conn() as conn:
            rows = conn.execute("SELECT level, COUNT(*) FROM notifications WHERE read_at IS NULL GROUP BY level")
            counts = {level: n for level, n in rows.fetchall()}
        return {"total": sum(counts.values()), **counts}

    def mark_read(self, ids: list[int] | None, actor: str, at: datetime) -> int:
        """Marks the given notices (all unread ones when ids is None) as read by `actor`."""
        with self._conn() as conn:
            if ids is None:
                cur = conn.execute("UPDATE notifications SET read_at = ?, read_by = ? WHERE read_at IS NULL",
                                   (at.isoformat(), actor))
            else:
                marks = ",".join("?" * len(ids)) or "NULL"
                cur = conn.execute(f"UPDATE notifications SET read_at = ?, read_by = ? "
                                   f"WHERE read_at IS NULL AND id IN ({marks})", (at.isoformat(), actor, *ids))
            conn.commit()
            return cur.rowcount
