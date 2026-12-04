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
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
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


PROBE_WAIT_MS = 5000   # same as every write's busy_timeout (migrate.connect)
PROBE_RECHECK_S = 5.0  # after a failed full probe: lock-only checks without waiting


class SqliteStore:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self._probe_failed_at = float("-inf")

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
            self.append_on(conn, events, outbox, expected_version)

    def append_on(
        self,
        conn: sqlite3.Connection,
        events: list[DomainEvent],
        outbox: list[dict] | None = None,
        expected_version: int | None = None,
    ) -> None:
        """``append`` on a connection the caller already holds in a write transaction.

        For adapters that must write their own rows and the audit events in one transaction
        (e.g. a scenario replay: run + ``scenario_replayed`` + ``run_pipeline`` job). The caller
        owns BEGIN IMMEDIATE / COMMIT / ROLLBACK; this only writes events, outbox and projections.
        """
        if not events:
            return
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
        """True when the store can be read and a write would get the lock (fail-closed check, R17).

        The probe waits as long as a real write does (busy_timeout 5 s). Under demo load the worker and a
        replay hold the write lock for up to ~3 s, so a shorter wait refused healthy writes. After a full
        probe fails, the next PROBE_RECHECK_S seconds only try the lock without waiting: a held lock
        (make chaos-db-lock) answers at once instead of stalling every 2 s poll, and a released lock is
        seen at once. Errors only ever return False, so the check stays fail-closed.
        """
        recheck = time.monotonic() - self._probe_failed_at < PROBE_RECHECK_S
        ok = self._probe(0 if recheck else PROBE_WAIT_MS)
        if ok:
            self._probe_failed_at = float("-inf")
        elif not recheck:
            self._probe_failed_at = time.monotonic()
        return ok

    def _probe(self, wait_ms: int) -> bool:
        try:
            with self._conn() as conn:
                conn.execute(f"PRAGMA busy_timeout={int(wait_ms)}")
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
        docs = self._list_docs(severity=severity, status=status, service=service)
        return [incident_from_doc(json.loads(d)) for d in docs]

    def list_incidents_json(
        self, *, severity: str | None = None, status: str | None = None, service: str | None = None
    ) -> str:
        """The same list as a JSON array, joined from the stored projection docs without parsing them.

        GET /api/incidents is the platform's own latency SLO route and is polled every 2 s by the UI; the
        doc_json is exactly incident_to_doc(incident), so a parse and re-encode per row is wasted CPU.
        """
        return "[" + ",".join(self._list_docs(severity=severity, status=status, service=service)) + "]"

    def _list_docs(self, *, severity: str | None, status: str | None, service: str | None) -> list[str]:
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
            return [r[0] for r in conn.execute(sql, args).fetchall()]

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

    # ------------------------------------------------------------ outbox / job queue (step 3)
    # Jobs come from append(..., outbox=[...]) (same transaction as the state change) or enqueue().
    # A worker claims one with a lease; a crashed worker's lease expires and the job runs again.
    # Side effects must be idempotent (Ebratul's idempotency_keys), the queue only guarantees at-least-once.

    def enqueue(self, topic: str, payload: dict, *, job_id: str | None = None) -> str:
        """Add a job outside a state change (e.g. scenario replay -> run_pipeline). Same job_id twice = one job."""
        job_id = job_id or self.next_id("job")
        with self._tx() as conn:
            conn.execute(
                "INSERT INTO outbox(id, event_id, topic, payload_json, created_at) VALUES (?, NULL, ?, ?, ?) "
                "ON CONFLICT(id) DO NOTHING",
                (job_id, topic, json.dumps(to_jsonable(payload), sort_keys=True), iso(datetime.now(UTC))),
            )
        return job_id

    def claim_next(self, topics: list[str], owner: str, lease_seconds: float = 60.0,
                   now: datetime | None = None) -> dict | None:
        """Atomically take the oldest pending job of `topics` whose lease is free or expired."""
        if not topics:
            return None
        now = now or datetime.now(UTC)
        until = iso(now + timedelta(seconds=lease_seconds))
        marks = ",".join("?" * len(topics))
        with self._tx() as conn:
            row = conn.execute(
                f"SELECT id FROM outbox WHERE dispatched_at IS NULL AND topic IN ({marks}) "
                "AND (lease_until IS NULL OR lease_until < ?) ORDER BY created_at, rowid LIMIT 1",
                (*topics, iso(now)),
            ).fetchone()
            if row is None:
                return None
            job = conn.execute(
                "UPDATE outbox SET lease_owner = ?, lease_until = ?, attempts = attempts + 1 WHERE id = ? "
                "RETURNING id, event_id, topic, payload_json, created_at, attempts",
                (owner, until, row[0]),
            ).fetchone()
        id_, event_id, topic, payload_json, created_at, attempts = job
        return {"id": id_, "event_id": event_id, "topic": topic, "payload": json.loads(payload_json),
                "created_at": created_at, "attempts": attempts}

    def complete_job(self, job_id: str, owner: str) -> bool:
        """Mark done. False if this worker no longer holds the lease (another worker took it over)."""
        with self._tx() as conn:
            cur = conn.execute(
                "UPDATE outbox SET dispatched_at = ?, lease_until = NULL, last_error = NULL "
                "WHERE id = ? AND lease_owner = ? AND dispatched_at IS NULL",
                (iso(datetime.now(UTC)), job_id, owner),
            )
        return cur.rowcount == 1

    def fail_job(self, job_id: str, owner: str, error: str, max_attempts: int = 5,
                 retry_after_seconds: float = 2.0, now: datetime | None = None) -> str:
        """Record a failure. Returns 'retry' (lease released after a short delay) or 'dead' (stopped retrying)."""
        now = now or datetime.now(UTC)
        with self._tx() as conn:
            row = conn.execute("SELECT attempts FROM outbox WHERE id = ? AND lease_owner = ?",
                               (job_id, owner)).fetchone()
            if row is None:
                return "lost"
            if row[0] >= max_attempts:
                conn.execute(
                    "UPDATE outbox SET dispatched_at = ?, lease_until = NULL, last_error = ? WHERE id = ?",
                    (iso(now), f"dead-letter after {row[0]} attempts: {error}", job_id),
                )
                return "dead"
            conn.execute(
                "UPDATE outbox SET lease_until = ?, last_error = ? WHERE id = ?",
                (iso(now + timedelta(seconds=retry_after_seconds)), error, job_id),
            )
            return "retry"

    def queue_stats(self, now: datetime | None = None) -> dict:
        """Queue depth, oldest pending age, dead letters - for /platform/status and alert #2."""
        now = now or datetime.now(UTC)
        with self._conn() as conn:
            depth, oldest = conn.execute(
                "SELECT COUNT(*), MIN(created_at) FROM outbox WHERE dispatched_at IS NULL"
            ).fetchone()
            (dead,) = conn.execute(
                "SELECT COUNT(*) FROM outbox WHERE last_error LIKE 'dead-letter%'"
            ).fetchone()
            by_topic = dict(conn.execute(
                "SELECT topic, COUNT(*) FROM outbox WHERE dispatched_at IS NULL GROUP BY topic"
            ).fetchall())
        age = (now - parse_dt(oldest)).total_seconds() if oldest else 0.0
        return {"depth": depth, "oldest_age_seconds": round(age, 1), "dead_letters": dead, "by_topic": by_topic}

    def job(self, job_id: str) -> dict | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT id, topic, payload_json, created_at, lease_owner, dispatched_at, attempts, last_error "
                "FROM outbox WHERE id = ?", (job_id,)
            ).fetchone()
        if row is None:
            return None
        keys = ("id", "topic", "payload", "created_at", "lease_owner", "dispatched_at", "attempts", "last_error")
        out = dict(zip(keys, row, strict=True))
        out["payload"] = json.loads(out["payload"])
        return out

    # ------------------------------------------------------------ heartbeats
    def beat(self, component: str, instance: str, info: dict | None = None) -> None:
        with self._tx() as conn:
            conn.execute(
                "INSERT INTO heartbeats(component, instance, beat_at, info_json) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(component) DO UPDATE SET instance=excluded.instance, beat_at=excluded.beat_at, "
                "info_json=excluded.info_json",
                (component, instance, iso(datetime.now(UTC)), json.dumps(info or {})),
            )

    def last_beat(self, component: str) -> dict | None:
        with self._conn() as conn:
            row = conn.execute("SELECT instance, beat_at, info_json FROM heartbeats WHERE component = ?",
                               (component,)).fetchone()
        if row is None:
            return None
        return {"instance": row[0], "beat_at": parse_dt(row[1]), "info": json.loads(row[2])}

    def beats(self, prefix: str) -> list[dict]:
        """All heartbeats whose component starts with `prefix` (e.g. "api:" -> one row per API instance)."""
        with self._conn() as conn:
            rows = conn.execute("SELECT component, instance, beat_at, info_json FROM heartbeats "
                                "WHERE component LIKE ? ORDER BY component", (prefix + "%",)).fetchall()
        return [{"component": r[0], "instance": r[1], "beat_at": parse_dt(r[2]), "info": json.loads(r[3])}
                for r in rows]

    # ------------------------------------------------------------ platform telemetry (step 5, R13)
    def record_requests(self, rows: list[tuple]) -> None:
        """rows: (ts_iso, instance, method, route, status, ms)."""
        if rows:
            with self._tx() as conn:
                conn.executemany("INSERT INTO api_requests(ts, instance, method, route, status, ms) "
                                 "VALUES (?, ?, ?, ?, ?, ?)", rows)

    def record_spans(self, rows: list[tuple]) -> None:
        """rows: (ts_iso, trace_id, span_id, parent_id, name, ms, status, process, attrs_json)."""
        if rows:
            with self._tx() as conn:
                conn.executemany("INSERT INTO platform_spans(ts, trace_id, span_id, parent_id, name, ms, status, process, "
                                 "attrs_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)

    def prune_telemetry(self, before: datetime) -> None:
        with self._tx() as conn:
            conn.execute("DELETE FROM api_requests WHERE ts < ?", (iso(before),))
            conn.execute("DELETE FROM platform_spans WHERE ts < ?", (iso(before),))

    def request_samples(self, since: datetime, route: str | None = None,
                        method: str | None = None) -> list[tuple[str, int, float]]:
        """(instance, status, ms) of every request since `since`, optionally one route."""
        sql, args = "SELECT instance, status, ms FROM api_requests WHERE ts >= ?", [iso(since)]
        if route is not None:
            sql, args = sql + " AND route = ?", [*args, route]
        if method is not None:
            sql, args = sql + " AND method = ?", [*args, method]
        with self._conn() as conn:
            return [tuple(r) for r in conn.execute(sql, args).fetchall()]

    def recent_spans(self, limit: int = 50, prefix: str | None = None) -> list[dict]:
        sql, args = "SELECT ts, trace_id, span_id, parent_id, name, ms, status, process, attrs_json FROM platform_spans", []
        if prefix:
            sql, args = sql + " WHERE name LIKE ?", [prefix + "%"]
        with self._conn() as conn:
            rows = conn.execute(sql + " ORDER BY ts DESC LIMIT ?", [*args, limit]).fetchall()
        keys = ("ts", "trace_id", "span_id", "parent_id", "name", "ms", "status", "process", "attrs")
        out = []
        for r in rows:
            d = dict(zip(keys, r, strict=True))
            d["attrs"] = json.loads(d["attrs"])
            out.append(d)
        return out

    def count_events(self, types: list[str], since: datetime) -> dict[str, int]:
        marks = ",".join("?" * len(types))
        with self._conn() as conn:
            rows = conn.execute(f"SELECT type, COUNT(*) FROM events WHERE type IN ({marks}) AND ts >= ? "
                                "GROUP BY type", (*types, iso(since))).fetchall()
        return {t: 0 for t in types} | dict(rows)

    def events_since(self, types: list[str], since: datetime) -> list[DomainEvent]:
        marks = ",".join("?" * len(types))
        with self._conn() as conn:
            rows = conn.execute(f"SELECT {_EVENT_COLS} FROM events WHERE type IN ({marks}) AND ts >= ? ORDER BY seq",
                                (*types, iso(since))).fetchall()
        return [_row_to_event(r) for r in rows]

    # ------------------------------------------------------------ alerts (statement §14B)
    def alerts(self) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute("SELECT name, condition, window, recovery, state, value, last_fired_at, "
                                "last_cleared_at, evaluated_at, evidence_json FROM alerts ORDER BY name").fetchall()
        keys = ("name", "condition", "window", "recovery", "state", "value", "last_fired_at", "last_cleared_at",
                "evaluated_at", "evidence")
        out = []
        for r in rows:
            d = dict(zip(keys, r, strict=True))
            d["evidence"] = json.loads(d["evidence"])
            out.append(d)
        return out

    def apply_alert(self, *, name: str, condition: str, window: str, recovery: str, firing: bool,
                    value: float | None, evidence: dict, now: datetime, actor: str = "platform") -> str | None:
        """Store one evaluation. On a state change append alert_fired / alert_cleared in the same transaction.

        Compare-and-set under the write lock: two evaluators (both API instances and the worker) seeing the
        same change produce exactly one event. Returns "fired", "cleared" or None.
        """
        evidence_json = json.dumps(to_jsonable(evidence), sort_keys=True)
        with self._tx() as conn:
            conn.execute("INSERT INTO alerts(name, condition, window, recovery) VALUES (?, ?, ?, ?) "
                         "ON CONFLICT(name) DO UPDATE SET condition=excluded.condition, window=excluded.window, "
                         "recovery=excluded.recovery", (name, condition, window, recovery))
            (state,) = conn.execute("SELECT state FROM alerts WHERE name = ?", (name,)).fetchone()
            conn.execute("UPDATE alerts SET value = ?, evaluated_at = ?, evidence_json = ? WHERE name = ?",
                         (value, iso(now), evidence_json, name))
            new_state = "firing" if firing else "clear"
            if new_state == state:
                return None
            column = "last_fired_at" if firing else "last_cleared_at"
            conn.execute(f"UPDATE alerts SET state = ?, {column} = ? WHERE name = ?", (new_state, iso(now), name))
            (n,) = conn.execute("INSERT INTO counters(name, value) VALUES ('event', 1) ON CONFLICT(name) "
                                "DO UPDATE SET value = value + 1 RETURNING value").fetchone()
            type_ = "alert_fired" if firing else "alert_cleared"
            payload = {"alert": name, "condition": condition, "window": window, "recovery": recovery,
                       "value": value, "evidence": evidence}
            conn.execute(
                "INSERT INTO events(id, entity_id, entity_type, type, actor, role, ts, payload_json, correlation_id) "
                "VALUES (?, ?, 'alert', ?, ?, 'system', ?, ?, NULL)",
                (format_id("event", n), f"alert:{name}", type_, actor, iso(now),
                 json.dumps(to_jsonable(payload), sort_keys=True)),
            )
        return "fired" if firing else "cleared"

    # ------------------------------------------------------------ alert storm grouping (scenario O)
    def incidents_by_group(self, run_id: str, group_key: str) -> list[Incident]:
        """Incidents of `run_id` opened with detail group_key (common upstream), newest first."""
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT v.doc_json FROM incidents_view v JOIN events e ON e.entity_id = v.id "
                "AND e.type = 'incident_detected' WHERE v.run_id = ? "
                "AND json_extract(e.payload_json, '$.group_key') = ? ORDER BY v.opened_at DESC, v.id DESC",
                (run_id, group_key),
            ).fetchall()
        return [incident_from_doc(json.loads(r[0])) for r in rows]
