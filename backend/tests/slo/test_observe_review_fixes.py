"""Regression tests for the Observe review (issue #21): the metrics port swap, verify on a
missing live value, half-written seed fixtures, success-only exclusions, a config change
that removes the burn, the atomic replay, naive observation windows and a zero-traffic
budget. Each test names the failure it guards against."""
from __future__ import annotations

import copy
import sqlite3
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from conftest import FIXTURES

from sardar.adapters.ingest import replay as replay_mod
from sardar.adapters.ingest.fixture_loader import FixtureError
from sardar.adapters.ingest.observe_store import ObserveStore
from sardar.adapters.ingest.replay import COMPLETE_MARKER, ReplayService, fixtures_root, seed_dir, seed_ready
from sardar.adapters.ingest.runs import RunCatalogAdapter
from sardar.adapters.metrics import factory
from sardar.adapters.metrics.factory import SelectedObserveSource
from sardar.adapters.metrics.prometheus_metrics import PrometheusMetrics
from sardar.adapters.metrics.sim_telemetry import ClusterSnapshot, faulty_fields, simulate_window
from sardar.adapters.resilience import CircuitBreaker
from sardar.adapters.store.migrate import migrate
from sardar.app import config, deps
from sardar.domain.errors import NotFound, ValidationFailed
from sardar.domain.impact.assess import assess_impact, parse_impact_spec
from sardar.domain.slo.budget import error_budget
from sardar.domain.slo.config import parse_slo_config
from sardar.domain.slo.evaluate import evaluate_requests

SRE = {"X-Role": "sre", "X-Actor": "sre-demo"}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("SARDAR_DB", str(tmp_path / "review.db"))
    config.settings.cache_clear()
    migrate(config.settings().db_path)
    store = deps.store()
    observe = ObserveStore(config.settings().db_path)
    yield ReplayService(observe, store), observe, store
    config.settings.cache_clear()


# ---------------------------------------------------------------- 1. ports.metrics swap

class FakeProm:
    """Answers every window query with 7 and every counter range with 1, 2, 3, ..."""

    def __init__(self):
        self.down = False
        self.queries: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("connection refused")
        q = request.url.params["query"]
        self.queries.append(q)
        if request.url.path.endswith("/query_range"):
            start, end = float(request.url.params["start"]), float(request.url.params["end"])
            step = int(request.url.params["step"])
            values = [[t, str(i + 1)] for i, t in enumerate(range(int(start), int(end) + 1, step))]
            return httpx.Response(200, json={"status": "success", "data": {"resultType": "matrix",
                                                                           "result": [{"metric": {}, "values": values}]}})
        return httpx.Response(200, json={"status": "success", "data": {"resultType": "vector",
                                                                       "result": [{"metric": {}, "value": [0, "7"]}]}})


@pytest.fixture()
def prom(monkeypatch):
    fake = FakeProm()
    adapter = PrometheusMetrics("http://prom:9090", None,
                                breaker=CircuitBreaker("metrics.prometheus.test", failure_threshold=1, reset_seconds=30),
                                client=httpx.Client(transport=httpx.MockTransport(fake)))
    monkeypatch.setattr(factory, "metrics_query", lambda choice, observe: adapter if choice == "prometheus" else observe)
    return fake


def test_run_catalog_series_follow_the_metrics_port(env, prom, monkeypatch):
    replay, observe, store = env
    run_id = replay.replay("A", seed=None, reading="corrected", actor="sre-demo", role="sre")["id"]
    catalog = RunCatalogAdapter(store)
    stored = observe.all_samples(run_id)
    assert stored and catalog.observe_source.all_samples(run_id) == stored          # fixture: the store

    monkeypatch.setattr(factory, "selected_metrics_choice", lambda: "prometheus")   # adapters.yaml edit
    got = catalog.observe_source.all_samples(run_id)
    assert [m.id for m in got] == [m.id for m in stored]                 # evidence ids still resolve
    assert {m.value for m in got} == {7.0} and catalog.observe_source.served_by == "prometheus"
    assert prom.queries and all(q.startswith("sum(") for q in prom.queries)
    # facts and requests stay on the store: Prometheus has no per-request records
    run = catalog.get_run(run_id)
    assert catalog.observe_source.requests(run_id, run.window_start, run.window_end) == \
        observe.requests(run_id, run.window_start, run.window_end)


def test_counters_come_from_prometheus_with_the_stored_timeline(env, prom):
    replay, observe, _ = env
    run_id = replay.replay("I", seed=None, reading="corrected", actor="sre-demo", role="sre")["id"]
    timeline, stored = observe.counters(run_id)
    source = SelectedObserveSource(observe, choice="prometheus")
    t2, got = source.counters(run_id)
    assert t2 == timeline and len(got) == len(stored)
    assert got[0].values[:3] == (1.0, 2.0, 3.0) and len(got[0].values) == timeline.points
    assert all(q.startswith("last_over_time(") for q in prom.queries)


class BackfilledProm:
    """A Prometheus that holds one counter the way the pack's counters_to_openmetrics.py backfills
    it: point i at window.start + i*step, a scrape-gap point simply absent. Range selectors include
    both ends, as in Prometheus 2.x."""

    def __init__(self, values: tuple, start: float, step: int):
        self.samples = {int(start) + i * step: v for i, v in enumerate(values) if v is not None}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        q = request.url.params["query"]
        rng = int(q.rsplit("[", 1)[1].split("s]")[0])
        lo, hi, step = (int(float(request.url.params[k])) for k in ("start", "end", "step"))
        values = []
        for t in range(lo, hi + 1, step):
            inside = [ts for ts in self.samples if t - rng <= ts <= t]
            if inside:
                values.append([t, str(self.samples[max(inside)])])
        return httpx.Response(200, json={"status": "success", "data": {"resultType": "matrix",
                                                                       "result": [{"metric": {}, "values": values}]}})


def test_backfilled_counters_match_the_store_point_for_point_and_keep_gaps(env, monkeypatch):
    """Live R7 run: every value came back one step late and the scrape gap was filled, because the
    Timeline stamps point i one step after the backfill does and `[60s]` reached the previous sample."""
    replay, observe, _ = env
    run_id = replay.replay("I", seed=None, reading="corrected", actor="sre-demo", role="sre")["id"]
    timeline, stored = observe.counters(run_id)
    series = next(s for s in stored if None in s.values)                 # one with a scrape gap
    fake = BackfilledProm(series.values, timeline.start.timestamp(), timeline.step_seconds)
    adapter = PrometheusMetrics("http://prom:9090", None,
                                breaker=CircuitBreaker("metrics.prometheus.backfill", failure_threshold=1, reset_seconds=30),
                                client=httpx.Client(transport=httpx.MockTransport(fake)))
    monkeypatch.setattr(factory, "metrics_query", lambda choice, obs: adapter if choice == "prometheus" else obs)

    _, got = SelectedObserveSource(observe, choice="prometheus").counters(run_id)
    same = next(g for g in got if g.name == series.name and g.labels == series.labels)
    assert same.values == series.values


def test_prometheus_outage_fails_over_to_the_store(env, prom):
    replay, observe, _ = env
    run_id = replay.replay("A", seed=None, reading="corrected", actor="sre-demo", role="sre")["id"]
    prom.down = True
    source = SelectedObserveSource(observe, choice="prometheus")
    assert source.all_samples(run_id) == observe.all_samples(run_id)
    assert source.served_by.startswith("fixture (failover: degraded: collector unavailable")


def test_a_failover_stays_visible_after_a_later_read_succeeds(env, prom):
    """One SLO report makes several series reads; a failover in an early one must not be
    hidden by a later one that Prometheus answered."""
    replay, observe, _ = env
    run_id = replay.replay("I", seed=None, reading="corrected", actor="sre-demo", role="sre")["id"]
    source = SelectedObserveSource(observe, choice="prometheus")
    prom.down = True
    assert source.counters(run_id) == observe.counters(run_id)
    prom.down = False
    source._prom().breaker.record_success()            # Prometheus is back: breaker closes
    source.counters(run_id)
    assert source.served_by == "prometheus"
    assert source.answered_by().startswith("fixture (failover:")


def test_each_slo_request_gets_its_own_source():
    from sardar.app.routers import slo
    assert slo.metrics_source() is not slo.metrics_source()


def test_an_unreachable_prometheus_is_given_a_short_timeout():
    adapter = PrometheusMetrics("http://prom:9090", None,
                                breaker=CircuitBreaker("metrics.prometheus.timeout", failure_threshold=3,
                                                       reset_seconds=30))
    t = adapter._client.timeout
    assert t.connect <= 0.5 and t.read <= 2.0     # three failures before the breaker opens: < 7 s


# ---------------------------------------------------------------- 2. verify on a missing live value

def test_missing_live_value_is_a_gap_not_a_recovery():
    sc = next(s for s in _part1_scenarios() if faulty_fields(s))
    state = ClusterSnapshot(values={("DestinationRule/no-such-object", "spec.x"): "1"}, now=sc.window_end,
                            applied_at=sc.window_end + timedelta(seconds=5))
    w = simulate_window(sc, "RUN-0001", state)
    assert w.mode == "unchanged" and w.reason.startswith("gap: the cluster has no live value")


def _part1_scenarios():
    from sardar.adapters.ingest.fixture_loader import FixtureLoader
    loader = FixtureLoader(FIXTURES)
    return [loader.load(s.id) for s in loader.list_scenarios() if s.part == "I"]


def test_a_removed_field_is_a_real_live_value():
    sc = next(s for s in _part1_scenarios() if faulty_fields(s) and not s.context.get("controllers")
              and not s.context.get("remediation_attempt"))
    state = ClusterSnapshot(values={(f.object_ref, f.field): None for f in faulty_fields(sc)}, now=sc.window_end,
                            applied_at=sc.window_end + timedelta(seconds=5))
    assert simulate_window(sc, "RUN-0001", state).mode != "unchanged"


# ---------------------------------------------------------------- 3. half-written seed fixtures

def test_half_written_seed_is_not_ready_and_a_read_never_generates(env, monkeypatch):
    out = seed_dir(424242)
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.json").write_text("{}", encoding="utf-8")        # index first, the rest never came
    try:
        assert not seed_ready(424242)
        called = []
        monkeypatch.setattr(replay_mod, "generate_fixtures", lambda *a, **k: called.append(a))
        with pytest.raises(NotFound):
            fixtures_root(424242, generate=False)
        assert called == []
    finally:
        import shutil
        shutil.rmtree(out, ignore_errors=True)


def test_a_failed_generation_leaves_no_set_behind(env, monkeypatch):
    def half_then_fail(tool, seed, out_dir, timeout=300):
        (out_dir / "index.json").parent.mkdir(parents=True, exist_ok=True)
        (out_dir / "index.json").write_text("{}", encoding="utf-8")
        raise FixtureError("make_fixtures failed for seed 31337: killed")

    monkeypatch.setattr(replay_mod, "generate_fixtures", half_then_fail)
    with pytest.raises(ValidationFailed):
        fixtures_root(31337)
    assert not seed_dir(31337).exists()
    assert not any(p.name.startswith(f".{seed_dir(31337).name}.tmp") for p in seed_dir(31337).parent.iterdir())


def test_a_good_generation_is_marked_complete(env, monkeypatch):
    def ok(tool, seed, out_dir, timeout=300):
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "index.json").write_text("{}", encoding="utf-8")
        return out_dir

    monkeypatch.setattr(replay_mod, "generate_fixtures", ok)
    try:
        root = fixtures_root(27182)
        assert root == seed_dir(27182) and (root / COMPLETE_MARKER).exists() and seed_ready(27182)
    finally:
        import shutil
        shutil.rmtree(seed_dir(27182), ignore_errors=True)


# ---------------------------------------------------------------- 4. success-only exclusion

def _req(i: int, route: str, outcome: str, t0: datetime) -> SimpleNamespace:
    return SimpleNamespace(id=f"R{i}", run_id="RUN-1", ts=t0 + timedelta(milliseconds=10 * i), route=route,
                           service="payments-api", outcome=outcome, attempt_number=1, is_canary=False,
                           mesh_rejected=False, latency_ms=20, request_key=None)


def test_an_exclusion_that_removes_only_successes_opens_nothing(slo_raw):
    raw = copy.deepcopy(slo_raw)
    raw["exclusions"].append({"id": "health-check", "enabled": True, "match": {"route_in": ["/healthz"]}})
    cfg = parse_slo_config(raw, "test")
    t0 = datetime(2026, 12, 3, 2, 0, tzinfo=UTC)
    obs = [_req(i, "/healthz", "success", t0) for i in range(500)]
    obs += [_req(500 + i, "/v1/payments/charge", "success", t0) for i in range(1000)]
    ev = evaluate_requests(obs, "payments-api", cfg, t0, t0 + timedelta(minutes=5), 5.0, metric_samples=[])
    assert next(r for r in ev.indicator.rules if r.rule_id == "health-check").removed == 500
    imp = assess_impact(ev, [], {}, parse_impact_spec(raw.get("impact")))
    assert imp.severity.severity is None, imp.severity.reason


# ---------------------------------------------------------------- 5. config change that removes the burn

def test_config_change_that_removes_the_burn_lowers_severity(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from test_slo_api import observe, replay

    monkeypatch.setenv("SARDAR_DB", str(tmp_path / "api.db"))
    config.settings.cache_clear()
    migrate(config.settings().db_path)
    from sardar.app.main import create_app
    client = TestClient(create_app())
    try:
        ctx = observe(replay(client, "A"))
        inc_id = ctx.incident.id
        assert client.get(f"/api/incidents/{inc_id}").json()["severity"] == "SEV-1"
        # an objective loose enough that 14.2% no longer burns any tier
        r = client.put("/api/slo/config", headers=SRE,
                       json={"reason": "test: loosen", "services": {"payments-api": {"objective": 0.5}}})
        assert r.status_code == 200, r.text
        after = client.get(f"/api/incidents/{inc_id}").json()
        assert after["severity"] == "SEV-3" and "no user-visible burn" in after["severity_reason"]
    finally:
        config.settings.cache_clear()


# ---------------------------------------------------------------- 6. atomic replay

def test_replay_writes_run_event_and_job_together_or_not_at_all(env, monkeypatch):
    replay, observe, _ = env
    db = config.settings().db_path

    def count():
        with sqlite3.connect(db) as c:
            return (c.execute("SELECT COUNT(*) FROM scenario_runs").fetchone()[0],
                    c.execute("SELECT COUNT(*) FROM events WHERE type = 'scenario_replayed'").fetchone()[0],
                    c.execute("SELECT COUNT(*) FROM outbox WHERE topic = 'run_pipeline'").fetchone()[0])

    replay.replay("A", seed=None, reading="corrected", actor="sre-demo", role="sre")
    assert count() == (1, 1, 1)

    real = sqlite3.Connection.executemany

    class Boom(sqlite3.OperationalError):
        pass

    def failing(self, sql, rows):          # the telemetry insert fails after the event was written
        if "metric_samples" in sql:
            raise Boom("database is locked")
        return real(self, sql, rows)

    monkeypatch.setattr(ObserveStore, "_conn", _patched_conn(failing))
    with pytest.raises(Boom):
        replay.replay("A", seed=None, reading="corrected", actor="sre-demo", role="sre")
    assert count() == (1, 1, 1)            # no orphan run, no event, no job


def _patched_conn(executemany):
    from contextlib import contextmanager

    from sardar.adapters.store.migrate import connect

    class Conn:
        def __init__(self, inner):
            self.inner = inner

        def __getattr__(self, name):
            return getattr(self.inner, name)

        def executemany(self, sql, rows):
            return executemany(self.inner, sql, rows)

    @contextmanager
    def _conn(self):
        inner = connect(self.db_path)
        try:
            yield Conn(inner)
        finally:
            inner.close()

    return _conn


# ---------------------------------------------------------------- 7 + nit

def test_naive_window_on_metric_observations_is_utc(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from test_slo_api import replay

    monkeypatch.setenv("SARDAR_DB", str(tmp_path / "api.db"))
    config.settings.cache_clear()
    migrate(config.settings().db_path)
    from sardar.app.main import create_app
    client = TestClient(create_app())
    try:
        run_id = replay(client, "A")
        run = client.get(f"/api/runs/{run_id}").json()
        start = datetime.fromisoformat(run["window_start"]).astimezone(UTC).replace(tzinfo=None)
        r = client.get("/api/observations", params={"run_id": run_id, "kind": "metrics",
                                                    "start": start.isoformat(),
                                                    "end": (start + timedelta(minutes=5)).isoformat()})
        assert r.status_code == 200 and r.json()["total"] == run["counts"]["metrics"]
    finally:
        config.settings.cache_clear()


def test_zero_expected_traffic_leaves_the_budget_untouched():
    assert error_budget(0.999, 30, 0.0, 0).remaining_ratio == 1.0
    assert error_budget(0.999, 30, 0.0, 3).remaining_ratio == 0.0


def test_get_scenarios_with_an_ungenerated_seed_lists_the_shipped_index(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("SARDAR_DB", str(tmp_path / "api.db"))
    config.settings.cache_clear()
    migrate(config.settings().db_path)
    monkeypatch.setattr(replay_mod, "generate_fixtures",
                        lambda *a, **k: pytest.fail("GET /scenarios must never generate"))
    from sardar.app.main import create_app
    client = TestClient(create_app())
    try:
        rows = client.get("/api/scenarios", params={"seed": 918273}).json()
        assert rows and all(r["seed_ready"] is False and r["seed"] == 918273 for r in rows)
        assert {r["id"] for r in rows} >= {"A", "H"}
    finally:
        config.settings.cache_clear()



def test_a_collector_outage_is_labelled_degraded_while_reads_keep_answering(env, monkeypatch):
    """R7 fault 3, live run: with the Collector stopped Prometheus still answers from what it holds,
    so no read failed over and nothing said degraded. The `up` check must label it."""
    import json

    from sardar.app.routers import platform

    def up(value: str):
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.params["query"] == 'up{job="otel-collector"}'
            return httpx.Response(200, json={"status": "success", "data": {"resultType": "vector", "result": [
                {"metric": {"job": "otel-collector"}, "value": [0, value]}]}})
        return PrometheusMetrics("http://prom:9090", None,
                                 breaker=CircuitBreaker("metrics.prometheus.up", failure_threshold=3, reset_seconds=30),
                                 client=httpx.Client(transport=httpx.MockTransport(handler)))

    monkeypatch.setattr(factory, "selected_metrics_choice", lambda: "prometheus")
    for value, labelled in (("0", True), ("1", False)):
        monkeypatch.setattr(factory, "_status_client", lambda url, v=value: up(v))
        degraded = json.loads(platform.ready().body)["degraded"]
        assert (factory.COLLECTOR_DEGRADED in degraded) is labelled
        assert platform.platform_status()["metrics_port"]["state"] == ("ok" if not labelled else
                                                                       "degraded: collector unavailable")

    monkeypatch.setattr(factory, "selected_metrics_choice", lambda: "fixture")
    assert factory.metrics_status() is None
