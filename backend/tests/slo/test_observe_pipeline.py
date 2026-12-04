"""Replay -> store -> Collect + Observe -> incident, end to end on a temporary DB.

Load is not detect: the replay only ingests and enqueues run_pipeline; the incident opens
when the Observe stage finds an anomaly, with indicator and severity recorded on it."""
from __future__ import annotations

import sqlite3

import pytest

from sardar.adapters.ingest.observe_store import ObserveStore
from sardar.adapters.ingest.replay import ReplayService, build_observe_stages, fixtures_root
from sardar.adapters.store.migrate import migrate
from sardar.app import config, deps
from sardar.domain.pipeline import Pipeline
from sardar.domain.types import PipelineContext, Severity


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("SARDAR_DB", str(tmp_path / "observe.db"))
    config.settings.cache_clear()
    migrate(config.settings().db_path)
    store = deps.store()
    observe = ObserveStore(config.settings().db_path)
    yield ReplayService(observe, store), observe, store, deps.incident_command()
    config.settings.cache_clear()


def _run(observe, incidents, run_id):
    run = observe.scenario_run(observe.get_run(run_id))
    ctx = PipelineContext(run=run, incident=None, anomaly=None)
    outcome = Pipeline(build_observe_stages(observe), incidents).run(ctx)
    return ctx, outcome


def _pending_jobs(db):
    with sqlite3.connect(db) as c:
        return [r[0] for r in c.execute("SELECT payload_json FROM outbox WHERE topic = 'run_pipeline'")]


def test_replay_ingests_without_opening_an_incident(env):
    replay, observe, store, _ = env
    doc = replay.replay("A", seed=None, reading="corrected", actor="sre-demo", role="sre")
    assert doc["id"].startswith("RUN-") and doc["counts"]["requests"] == 30000
    assert store.list_incidents() == []                                   # load != detect
    assert any(doc["id"] in p for p in _pending_jobs(config.settings().db_path))
    again = replay.replay("A", seed=None, reading="corrected", actor="sre-demo", role="sre")
    assert again["id"] != doc["id"] and observe.get_run(doc["id"]) is not None   # history kept


def test_observe_opens_sev1_with_indicator_and_impact(env):
    replay, observe, store, incidents = env
    run_id = replay.replay("D", seed=None, reading="corrected", actor="sre-demo", role="sre")["id"]
    ctx, outcome = _run(observe, incidents, run_id)
    assert outcome.completed == ["collect", "observe"] and outcome.stopped_at is None
    inc = store.get_incident(ctx.incident.id)
    assert inc.severity is Severity.SEV_1 and "tier 1" in inc.severity_reason
    assert inc.sli is not None and (inc.sli.bad, inc.sli.total) == (1200, 30000)
    assert inc.impact is not None and inc.impact.amplification == pytest.approx(3)
    assert inc.signature == f"{run_id}:payments-api:availability"


def test_same_run_observed_twice_joins_the_open_incident(env):
    replay, observe, store, incidents = env
    run_id = replay.replay("A", seed=None, reading="corrected", actor="sre-demo", role="sre")["id"]
    first, _ = _run(observe, incidents, run_id)
    second, _ = _run(observe, incidents, run_id)
    assert first.incident.id == second.incident.id and len(store.list_incidents()) == 1


def test_canary_only_is_sev2_without_page(env):
    replay, observe, store, incidents = env
    run_id = replay.replay("B", seed=None, reading="corrected", actor="sre-demo", role="sre")["id"]
    ctx, _ = _run(observe, incidents, run_id)
    inc = store.get_incident(ctx.incident.id)
    assert ctx.anomaly.kind == "canary" and inc.severity is Severity.SEV_2
    assert not inc.sli.page


def test_long_run_opens_the_worst_and_carries_the_rest_as_related(env):
    replay, observe, store, incidents = env
    run_id = replay.replay("N", seed=None, reading="corrected", actor="sre-demo", role="sre")["id"]
    ctx, outcome = _run(observe, incidents, run_id)
    [inc] = store.list_incidents()                                  # the runner opens one incident
    assert inc.signature == f"{run_id}:payments-api:latency" and inc.severity is Severity.SEV_1
    related = ctx.anomaly.detail["related"]
    merchant = next(r for r in related if r["kind"] == "merchant")
    assert merchant["severity"] == "SEV-2" and merchant["signature"].startswith(f"{run_id}:payments-api:merchant:")


def test_internal_upstream_failure_opens_sev2_on_a_72h_run(env):
    replay, observe, store, incidents = env
    run_id = replay.replay("M", seed=None, reading="corrected", actor="sre-demo", role="sre")["id"]
    ctx, _ = _run(observe, incidents, run_id)
    inc = store.get_incident(ctx.incident.id)
    assert ctx.anomaly.kind == "availability" and ctx.anomaly.detail["scope"] == "internal"
    assert inc.severity is Severity.SEV_2 and "internal dependency" in inc.severity_reason
    assert "assumption" in inc.severity_reason


def test_observe_returns_events_and_never_writes_them(env):
    replay, observe, store, _ = env
    from sardar.domain.events import EventType
    run_id = replay.replay("A", seed=None, reading="corrected", actor="sre-demo", role="sre")["id"]
    stages = build_observe_stages(observe)
    ctx = PipelineContext(run=observe.scenario_run(observe.get_run(run_id)), incident=None, anomaly=None)
    for stage in stages:
        result = stage.run(ctx)
    assert [e.type for e in result.events] == [EventType.INDICATOR_COMPUTED, EventType.SEVERITY_CHANGED]
    assert store.list_incidents() == [] and ctx.incident is None

def test_metrics_query_over_the_store(env):
    replay, observe, _, _ = env
    run_id = replay.replay("A", seed=None, reading="corrected", actor="sre-demo", role="sre")["id"]
    run = observe.scenario_run(observe.get_run(run_id))
    rows = observe.requests(run_id, run.window_start, run.window_end, "payments-api")
    assert len(rows) == 30000 and rows[0].run_id == run_id
    sample = observe.all_samples(run_id)[0]
    got = observe.series(run_id, sample.name, sample.labels, run.window_start, run.window_end)
    assert sample.id in {m.id for m in got}


def test_unknown_scenario_is_not_found(env):
    from sardar.domain.errors import NotFound
    replay, *_ = env
    with pytest.raises(NotFound):
        replay.replay("ZZ", seed=None, reading="corrected", actor="sre-demo", role="sre")


def test_fixture_root_falls_back_to_the_organizer_pack(env):
    assert (fixtures_root() / "index.json").exists()


def test_advanced_replay_hands_whole_otlp_payloads_to_the_evidence_store(env):
    from datetime import UTC, datetime

    from sardar.adapters.logs.sqlite import SqliteLogQuery
    from sardar.adapters.traces.sqlite import SqliteTraceQuery

    replay, *_ = env
    doc = replay.replay("Q", seed=None, reading="corrected", actor="sre-demo", role="sre")
    assert doc["counts"]["handoff"] == {"logs": "stored", "spans": "stored", "changes": "stored"}
    db = config.settings().db_path
    start, end = datetime(2000, 1, 1, tzinfo=UTC), datetime(2100, 1, 1, tzinfo=UTC)
    assert SqliteLogQuery(db).search(doc["id"], start, end)       # OTLP logs, not just "resourceLogs"
    assert SqliteTraceQuery(db).search(doc["id"], start, end)     # OTLP spans, not just "resourceSpans"
