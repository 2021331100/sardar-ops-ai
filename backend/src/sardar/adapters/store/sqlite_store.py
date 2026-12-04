"""SQLite event store (AuditStore + IdGenerator + IncidentViews). Owner: Sagor.

- WAL + busy_timeout=5000, one short-lived connection per call: safe for two API instances, the worker
  and FastAPI's thread pool sharing data/sardar.db.
- append(): events + outbox rows + incidents_view projection in ONE `BEGIN IMMEDIATE` transaction.
  expected_version = number of events the entity already has; a mismatch raises VersionConflict.
- rebuild_projections() replays the whole stream through domain.incidents.project (CQRS rebuild).
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from sardar.adapters.store.migrate import connect
from sardar.domain.codec import iso, parse_dt, to_jsonable
from sardar.domain.errors import VersionConflict
from sardar.domain.events import DomainEvent
from sardar.domain.ids import format_id
from sardar.domain.incidents import incident_from_doc, incident_to_doc, project
from sardar.domain.types import Incident

_EVENT_COLS = "seq, id, entity_id, entity_type, type, actor, role, ts, payload_json, correlation_id"


def _row_to_event(row: tuple) -> DomainEvent:
    seq, id_, entity_id, entity_type, type_, actor, role, ts, payload_json, correlation_id = row
    return DomainEvent(
        id=id_,
        seq=seq,
        entity_id=entity_id,
        entity_type=entity_type,
        type=type_,
        actor=actor,
        role=role,
        ts=parse_dt(ts),
        payload=json.loads(payload_json),
        correlation_id=correlation_id,
    )


class SqliteStore:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)

    # ------------------------------------------------------------ plumbing
    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = connect(self.db_path)
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        """Write transaction. IMMEDIATE takes the write lock up front, so read-check-write is atomic."""
        with self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")

    # ------------------------------------------------------------ IdGenerator
    def next_id(self, kind: str) -> str:
        with self._tx() as conn:
            (value,) = conn.execute(
                "INSERT INTO counters(name, value) VALUES (?, 1) "
                "ON CONFLICT(name) DO UPDATE SET value = value + 1 RETURNING value",
                (kind,),
            ).fetchone()
        return format_id(kind, value)

    # ------------------------------------------------------------ AuditStore
    def append(
        self,
        events: list[DomainEvent],
        outbox: list[dict] | None = None,
        expected_version: int | None = None,
    ) -> None:
        if not events:
            return
        with self._tx() as conn:
            if expected_version is not None:
                entity_ids = {e.entity_id for e in events}
                if len(entity_ids) != 1:
                    raise ValueError("expected_version needs all events on one entity")
                (entity_id,) = entity_ids
                (current,) = conn.execute("SELECT COUNT(*) FROM events WHERE entity_id = ?", (entity_id,)).fetchone()
                if current != expected_version:
                    raise VersionConflict(
                        f"{entity_id} changed concurrently",
                        detail=f"expected version {expected_version}, found {current}; reload and retry",
                    )
            for e in events:
                conn.execute(
                    "INSERT INTO events(id, entity_id, entity_type, type, actor, role, ts, payload_json, correlation_id) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        e.id, e.entity_id, e.entity_type, e.type, e.actor, e.role, iso(e.ts),
                        json.dumps(to_jsonable(e.payload), sort_keys=True), e.correlation_id,
                    ),
                )
            now = iso(datetime.now(UTC))
            for i, job in enumerate(outbox or []):
                conn.execute(
                    "INSERT INTO outbox(id, event_id, topic, payload_json, created_at) VALUES (?, ?, ?, ?, ?)",
                    (
                        job.get("id") or f"{events[-1].id}-job{i}",
                        job.get("event_id", events[-1].id),
                        job["topic"],
                        json.dumps(to_jsonable(job.get("payload", {})), sort_keys=True),
                        now,
                    ),
                )
            try:
                for e in events:
                    if e.entity_type == "incident":
                        self._project(conn, e)
            except sqlite3.IntegrityError as exc:  # uq_incidents_open_signature: a concurrent open won
                raise VersionConflict("An open incident with this signature already exists", detail=str(exc)) from exc

    def load(self, entity_id: str) -> list[DomainEvent]:
        with self._conn() as conn:
            rows = conn.execute(
                f"SELECT {_EVENT_COLS} FROM events WHERE entity_id = ? ORDER BY seq", (entity_id,)
            ).fetchall()
        return [_row_to_event(r) for r in rows]

    def stream(self, after_seq: int = 0, limit: int = 500) -> list[DomainEvent]:
        with self._conn() as conn:
            rows = conn.execute(
                f"SELECT {_EVENT_COLS} FROM events WHERE seq > ? ORDER BY seq LIMIT ?", (after_seq, limit)
            ).fetchall()
        return [_row_to_event(r) for r in rows]

    def healthy(self) -> bool:
        """True when the store can be read and the write lock can be taken (fail-closed check, R17)."""
        try:
            with self._conn() as conn:
                conn.execute("SELECT 1 FROM events LIMIT 1").fetchall()
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("ROLLBACK")
            return True
        except Exception:
            return False

    # ------------------------------------------------------------ projection (CQRS)
    @staticmethod
    def _load_view(conn: sqlite3.Connection, incident_id: str) -> Incident | None:
        row = conn.execute("SELECT doc_json FROM incidents_view WHERE id = ?", (incident_id,)).fetchone()
        return incident_from_doc(json.loads(row[0])) if row else None

    @staticmethod
    def _save_view(conn: sqlite3.Connection, inc: Incident) -> None:
        conn.execute(
            "INSERT INTO incidents_view(id, run_id, service, summary, signature, status, severity, severity_reason, "
            "autonomy, budget_consumed, opened_at, closed_at, recurrence_of, version, doc_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET run_id=excluded.run_id, service=excluded.service, "
            "summary=excluded.summary, signature=excluded.signature, status=excluded.status, "
            "severity=excluded.severity, severity_reason=excluded.severity_reason, autonomy=excluded.autonomy, "
            "budget_consumed=excluded.budget_consumed, opened_at=excluded.opened_at, closed_at=excluded.closed_at, "
            "recurrence_of=excluded.recurrence_of, version=excluded.version, doc_json=excluded.doc_json",
            (
                inc.id, inc.run_id, inc.service, inc.summary, inc.signature, inc.status.value, inc.severity.value,
                inc.severity_reason, inc.autonomy.value, inc.budget_consumed, iso(inc.opened_at),
                iso(inc.closed_at) if inc.closed_at else None, inc.recurrence_of, inc.version,
                json.dumps(incident_to_doc(inc), sort_keys=True),
            ),
        )

    def _project(self, conn: sqlite3.Connection, event: DomainEvent) -> None:
        updated = project(self._load_view(conn, event.entity_id), event)
        if updated is not None:
            self._save_view(conn, updated)

    def rebuild_projections(self) -> int:
        """Drop incidents_view and rebuild it from the event stream. Returns the number of incidents."""
        with self._tx() as conn:
            conn.execute("DELETE FROM incidents_view")
            rows = conn.execute(
                f"SELECT {_EVENT_COLS} FROM events WHERE entity_type = 'incident' ORDER BY seq"
            ).fetchall()
            for row in rows:
                self._project(conn, _row_to_event(row))
            (n,) = conn.execute("SELECT COUNT(*) FROM incidents_view").fetchone()
        return n

    # ------------------------------------------------------------ IncidentViews
    def get_incident(self, incident_id: str) -> Incident | None:
        with self._conn() as conn:
            return self._load_view(conn, incident_id)

    def list_incidents(
        self, *, severity: str | None = None, status: str | None = None, service: str | None = None
    ) -> list[Incident]:
        where, args = [], []
        for col, value in (("severity", severity), ("status", status), ("service", service)):
            if value is not None:
                where.append(f"{col} = ?")
                args.append(value)
        sql = "SELECT doc_json FROM incidents_view"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY opened_at DESC, id DESC"
        with self._conn() as conn:
            rows = conn.execute(sql, args).fetchall()
        return [incident_from_doc(json.loads(r[0])) for r in rows]

    def incidents_by_signature(self, signature: str) -> list[Incident]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT doc_json FROM incidents_view WHERE signature = ? ORDER BY opened_at DESC, id DESC",
                (signature,),
            ).fetchall()
        return [incident_from_doc(json.loads(r[0])) for r in rows]

    def history(self, entity_id: str) -> list[DomainEvent]:
        with self._conn() as conn:
            rows = conn.execute(
                f"SELECT {_EVENT_COLS} FROM events WHERE entity_id = ? OR correlation_id = ? ORDER BY seq",
                (entity_id, entity_id),
            ).fetchall()
        return [_row_to_event(r) for r in rows]
