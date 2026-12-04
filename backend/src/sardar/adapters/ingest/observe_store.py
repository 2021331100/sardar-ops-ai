"""SQLite tables owned by Milon: scenario_runs, request_observations, metric_samples,
counters_72h, slo_config_versions (migrations/10_milon_observe.sql).

Implements the MetricsQuery port (CONTRACTS §4) over what a replay ingested, plus the
ObserveSource reads the Observe stage needs (run facts, all samples, 72 h counters).
Other owners read this data only through these methods, never the tables.
"""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sardar.adapters.store.migrate import connect
from sardar.domain.codec import iso, parse_dt, to_jsonable
from sardar.domain.events import DomainEvent
from sardar.domain.slo.counters import CounterSeries, Timeline, label_match
from sardar.domain.slo.export import selector
from sardar.domain.types import MetricSample, RequestObservation, ScenarioRun


def _ts(value: datetime) -> str:
    return iso(value)


def _append_event(conn: sqlite3.Connection, e: DomainEvent, jobs: list[dict[str, Any]]) -> None:
    """Write one platform event and its outbox jobs on ``conn``.

    Same rows as Sagor's ``SqliteStore.append`` writes (events, outbox), done here only so they
    share the run's transaction. Platform events have no incident projection, so none is needed.
    """
    conn.execute(
        "INSERT INTO events(id, entity_id, entity_type, type, actor, role, ts, payload_json, correlation_id) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (e.id, e.entity_id, e.entity_type, e.type, e.actor, e.role, iso(e.ts),
         json.dumps(to_jsonable(e.payload), sort_keys=True), e.correlation_id),
    )
    now = iso(datetime.now(UTC))
    for i, job in enumerate(jobs):
        conn.execute(
            "INSERT INTO outbox(id, event_id, topic, payload_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (job.get("id") or f"{e.id}-job{i}", job.get("event_id", e.id), job["topic"],
             json.dumps(to_jsonable(job.get("payload", {})), sort_keys=True), now),
        )


class ObserveStore:
    source = "fixture"

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = connect(self.db_path)
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")

    # ---------------------------------------------------------------- write (replay)

    def create_run(self, run: ScenarioRun, *, title: str, part: str, source_file: str,
                   requests_per_second: float, context: dict[str, Any], counts: dict[str, Any],
                   actor: str, requests: Iterable[dict[str, Any]] = (),
                   samples: Iterable[dict[str, Any]] = (),
                   counters: tuple[Timeline, list[CounterSeries]] | None = None,
                   event: DomainEvent | None = None, jobs: Iterable[dict[str, Any]] = ()) -> None:
        """One transaction: the run row, everything it ingested, and the ``scenario_replayed`` event
        with its outbox jobs appear together or not at all, so a replay never leaves a run that no
        ``run_pipeline`` job will ever pick up."""
        with self._tx() as conn:
            if event is not None:
                _append_event(conn, event, list(jobs))
            conn.execute(
                "INSERT INTO scenario_runs(id, scenario, title, part, source_file, seed, reading, window_start, "
                "window_end, sim_now, requests_per_second, context_json, counts_json, created_at, created_by) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run.id, run.scenario, title, part, source_file, run.seed, run.reading, _ts(run.window_start),
                 _ts(run.window_end), _ts(run.sim_now), float(requests_per_second),
                 json.dumps(context, default=str), json.dumps(counts), _ts(datetime.now(UTC)), actor),
            )
            conn.executemany(
                "INSERT INTO request_observations(run_id, id, ts, route, service, outcome, attempt_number, "
                "is_canary, mesh_rejected, latency_ms, request_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ((run.id, r["id"], _ts(r["ts"]), r["route"], r["service"], r["outcome"], int(r["attempt_number"]),
                  int(bool(r["is_canary"])), int(bool(r["mesh_rejected"])), int(r.get("latency_ms") or 0),
                  r.get("request_key")) for r in requests),
            )
            conn.executemany(
                "INSERT INTO metric_samples(run_id, id, name, labels_json, window_start, window_end, value) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                ((run.id, m["id"], m["name"], json.dumps(m["labels"], sort_keys=True), _ts(m["window_start"]),
                  _ts(m["window_end"]), m["value"]) for m in samples),
            )
            if counters is not None:
                timeline, series = counters
                conn.executemany(
                    "INSERT INTO counters_72h(run_id, series_no, name, labels_json, kind, start, step_seconds, "
                    "points, values_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    ((run.id, n, s.name, json.dumps(s.labels, sort_keys=True), s.kind, _ts(timeline.start),
                      timeline.step_seconds, timeline.points, json.dumps(list(s.values)))
                     for n, s in enumerate(series, start=1)),
                )

    # ---------------------------------------------------------------- runs

    @staticmethod
    def _run_doc(row: sqlite3.Row | tuple, cols: list[str]) -> dict[str, Any]:
        doc = dict(zip(cols, row, strict=True))
        doc["context"] = json.loads(doc.pop("context_json"))
        doc["counts"] = json.loads(doc.pop("counts_json"))
        return doc

    def _runs(self, where: str = "", args: tuple = ()) -> list[dict[str, Any]]:
        with self._conn() as conn:
            cur = conn.execute(f"SELECT * FROM scenario_runs {where} ORDER BY created_at DESC, id DESC", args)
            cols = [c[0] for c in cur.description]
            return [self._run_doc(r, cols) for r in cur.fetchall()]

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        rows = self._runs("WHERE id = ?", (run_id,))
        return rows[0] if rows else None

    def list_runs(self, scenario: str | None = None) -> list[dict[str, Any]]:
        return self._runs("WHERE scenario = ?", (scenario,)) if scenario else self._runs()

    @staticmethod
    def scenario_run(doc: dict[str, Any]) -> ScenarioRun:
        return ScenarioRun(id=doc["id"], scenario=doc["scenario"], seed=doc["seed"], reading=doc["reading"],
                           window_start=parse_dt(doc["window_start"]), window_end=parse_dt(doc["window_end"]),
                           sim_now=parse_dt(doc["sim_now"]))

    # ---------------------------------------------------------------- MetricsQuery

    def requests(self, run_id: str, start: datetime, end: datetime,
                 service: str | None = None) -> list[RequestObservation]:
        sql = ("SELECT id, ts, route, service, outcome, attempt_number, is_canary, mesh_rejected, latency_ms, "
               "request_key FROM request_observations WHERE run_id = ? AND ts >= ? AND ts < ?")
        args: list[Any] = [run_id, _ts(start), _ts(end)]
        if service is not None:
            sql += " AND service = ?"
            args.append(service)
        with self._conn() as conn:
            rows = conn.execute(sql + " ORDER BY ts, id", args).fetchall()
        return [RequestObservation(id=r[0], run_id=run_id, ts=parse_dt(r[1]), route=r[2], service=r[3],
                                   outcome=r[4], attempt_number=r[5], is_canary=bool(r[6]),
                                   mesh_rejected=bool(r[7]), latency_ms=r[8], request_key=r[9]) for r in rows]

    def _samples(self, run_id: str, name: str | None = None) -> list[MetricSample]:
        sql = "SELECT id, name, labels_json, window_start, window_end, value FROM metric_samples WHERE run_id = ?"
        args: list[Any] = [run_id]
        if name is not None:
            sql += " AND name = ?"
            args.append(name)
        with self._conn() as conn:
            rows = conn.execute(sql + " ORDER BY id", args).fetchall()
        return [MetricSample(id=r[0], run_id=run_id, name=r[1], labels=json.loads(r[2]),
                             window_start=parse_dt(r[3]), window_end=parse_dt(r[4]), value=r[5]) for r in rows]

    def series(self, run_id: str, name: str, match: dict[str, str],
               start: datetime, end: datetime) -> list[MetricSample]:
        out = [m for m in self._samples(run_id, name)
               if label_match(m.labels, match) and m.window_end > start and m.window_start < end]
        rows = [(n, s) for n, s in self._counter_rows(run_id, name) if label_match(s.labels, match)]
        if not rows:
            return out
        timeline = self._timeline_of(run_id)
        step = timedelta(seconds=timeline.step_seconds)
        for n, s in rows:
            for i, value in enumerate(s.values):
                w_end = timeline.time_of(i)
                w_start = w_end - step
                if w_end > start and w_start < end:
                    out.append(MetricSample(id=f"CTR-{n:04d}-{i:05d}", run_id=run_id, name=s.name,
                                            labels=dict(s.labels), window_start=w_start, window_end=w_end,
                                            value=value))
        return out

    def describe_query(self, name: str, match: dict[str, str]) -> str:
        return f"{self.source}: {name}{selector(match)}"

    # ---------------------------------------------------------------- ObserveSource

    def run_facts(self, run_id: str) -> dict[str, Any] | None:
        doc = self.get_run(run_id)
        if doc is None:
            return None
        return {"part": doc["part"], "context": doc["context"],
                "requests_per_second": doc["requests_per_second"], "scenario": doc["scenario"]}

    def all_samples(self, run_id: str) -> list[MetricSample]:
        return self._samples(run_id)

    def sample(self, run_id: str, sample_id: str) -> MetricSample | None:
        return next((m for m in self._samples(run_id) if m.id == sample_id), None)

    def _counter_rows(self, run_id: str, name: str | None = None) -> list[tuple[int, CounterSeries]]:
        sql = "SELECT series_no, name, labels_json, kind, values_json FROM counters_72h WHERE run_id = ?"
        args: list[Any] = [run_id]
        if name is not None:
            sql += " AND name = ?"
            args.append(name)
        with self._conn() as conn:
            rows = conn.execute(sql + " ORDER BY series_no", args).fetchall()
        return [(r[0], CounterSeries(name=r[1], labels=json.loads(r[2]), values=tuple(json.loads(r[4])), kind=r[3]))
                for r in rows]

    def _timeline_of(self, run_id: str) -> Timeline:
        with self._conn() as conn:
            row = conn.execute("SELECT start, step_seconds, points FROM counters_72h WHERE run_id = ? LIMIT 1",
                               (run_id,)).fetchone()
        return Timeline(parse_dt(row[0]), int(row[1]), int(row[2]))

    def counters(self, run_id: str) -> tuple[Timeline, list[CounterSeries]] | None:
        rows = self._counter_rows(run_id)
        if not rows:
            return None
        return self._timeline_of(run_id), [s for _, s in rows]

    # ---------------------------------------------------------------- observations listing (API)

    def count(self, run_id: str) -> dict[str, int]:
        with self._conn() as conn:
            out = {}
            for table in ("request_observations", "metric_samples", "counters_72h"):
                (out[table],) = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE run_id = ?", (run_id,)).fetchone()
        return out

    def page_requests(self, run_id: str, start: datetime | None, end: datetime | None,
                      limit: int, offset: int) -> list[RequestObservation]:
        lo = start or datetime(1970, 1, 1, tzinfo=UTC)
        hi = end or datetime(9999, 1, 1, tzinfo=UTC)
        return self.requests(run_id, lo, hi)[offset:offset + limit]

    # ---------------------------------------------------------------- SLO config versions

    def latest_config(self) -> tuple[str, dict[str, Any]] | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT version, config_json FROM slo_config_versions ORDER BY seq DESC LIMIT 1").fetchone()
        return (row[0], json.loads(row[1])) if row else None

    def save_config(self, raw: dict[str, Any], actor: str, role: str, reason: str) -> str:
        with self._tx() as conn:
            (seq,) = conn.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM slo_config_versions").fetchone()
            version = f"v{seq}"
            conn.execute(
                "INSERT INTO slo_config_versions(version, seq, created_at, actor, role, reason, config_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (version, seq, _ts(datetime.now(UTC)), actor, role, reason, json.dumps(raw, sort_keys=True)),
            )
        return version

    def config_history(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT version, created_at, actor, role, reason FROM slo_config_versions "
                                "ORDER BY seq DESC").fetchall()
        return [dict(zip(("version", "created_at", "actor", "role", "reason"), r, strict=True)) for r in rows]
