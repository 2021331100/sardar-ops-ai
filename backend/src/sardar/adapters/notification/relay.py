"""Relay: the event history -> NotificationHub, in order, each batch delivered by one process. Owner: Ebratul.

Runs on the worker's periodic tick and when GET /notifications catches up; with two API instances and the
worker, three processes tick the same cursor. Each one claims a batch first, with a compare-and-set on the
cursor (`last_seq` moves from what it read to the batch's last seq only if nobody moved it meanwhile), and
publishes only a batch it claimed. So the log line is written once per notice, never by two processes.
The cost is at-most-once: a process that dies between the claim and the publish loses that batch's notices
(the history still has every event). The in-app inbox ignores a duplicate event_id in any case.

`adapters.yaml ports.notification`: `in_app` (inbox + log line) or `log` (log line only).
"""
from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sardar.adapters.notification.in_app import InAppNotifier
from sardar.adapters.notification.log import LogNotifier
from sardar.adapters.store.migrate import connect
from sardar.domain.remediation.notifications import NotificationHub

CURSOR = "notifications"


def hub_for(mode: str, db_path: str | Path, on_error: Any = None) -> NotificationHub:
    subscribers: list[Any] = [LogNotifier()]
    if mode != "log":
        subscribers.insert(0, InAppNotifier(db_path))
    return NotificationHub(subscribers, on_error=on_error or _log_error)


def _log_error(name: str, exc: Exception) -> None:
    logging.getLogger("sardar.notify").warning("notification %s failed: %s", name, exc)


class NotificationRelay:
    def __init__(self, store: Any, hub: NotificationHub, db_path: str | Path, batch: int = 200) -> None:
        self.store = store
        self.hub = hub
        self.db_path = Path(db_path)
        self.batch = batch

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = connect(self.db_path)
        try:
            yield conn
        finally:
            conn.close()

    def cursor(self) -> int:
        with self._conn() as conn:
            row = conn.execute("SELECT last_seq FROM notification_cursor WHERE name = ?", (CURSOR,)).fetchone()
        return int(row[0]) if row else 0

    def _claim(self, read: int, to: int) -> bool:
        """Moves the cursor from `read` to `to` only if it still reads `read`. True: this batch is ours."""
        with self._conn() as conn:
            conn.execute("INSERT OR IGNORE INTO notification_cursor (name, last_seq) VALUES (?, 0)", (CURSOR,))
            cur = conn.execute("UPDATE notification_cursor SET last_seq = ? WHERE name = ? AND last_seq = ?",
                               (to, CURSOR, read))
            conn.commit()
            return cur.rowcount == 1

    def tick(self, max_batches: int = 10) -> int:
        """Publishes every event after the cursor (up to max_batches * batch). Returns notices sent."""
        sent = 0
        for _ in range(max_batches):
            read = self.cursor()
            events = self.store.stream(after_seq=read, limit=self.batch)
            if not events:
                break
            if not self._claim(read, max(e.seq or 0 for e in events)):
                break   # another process claimed this batch: it publishes it
            for event in events:
                if self.hub.publish(event) is not None:
                    sent += 1
            if len(events) < self.batch:
                break
        return sent
