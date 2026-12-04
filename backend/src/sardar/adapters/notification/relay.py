"""Relay: the event history -> NotificationHub, in order, at least once. Owner: Ebratul.

Runs on the worker's periodic tick. It reads events after its cursor from the store's ordered stream,
publishes each one, and moves the cursor after each batch. A crash between publish and cursor update
replays the batch; the in-app inbox ignores the duplicates (event_id is unique).

`adapters.yaml ports.notification`: `in_app` (inbox + log line) or `log` (log line only).
"""
from __future__ import annotations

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
    return NotificationHub(subscribers, on_error=on_error)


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

    def _save(self, seq: int) -> None:
        with self._conn() as conn:
            conn.execute("INSERT INTO notification_cursor (name, last_seq) VALUES (?, ?) "
                         "ON CONFLICT(name) DO UPDATE SET last_seq = MAX(last_seq, excluded.last_seq)", (CURSOR, seq))
            conn.commit()

    def tick(self, max_batches: int = 10) -> int:
        """Publishes every event after the cursor (up to max_batches * batch). Returns notices sent."""
        sent = 0
        for _ in range(max_batches):
            events = self.store.stream(after_seq=self.cursor(), limit=self.batch)
            if not events:
                break
            for event in events:
                if self.hub.publish(event) is not None:
                    sent += 1
            self._save(max(e.seq or 0 for e in events))
            if len(events) < self.batch:
                break
        return sent
