"""The platform's own observability (R13, statement §14B) and alert storm grouping (scenario O). Owner: Sagor."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from sardar.adapters.clock import FrozenClock
from sardar.adapters.store.migrate import migrate
from sardar.adapters.store.sqlite_store import SqliteStore
from sardar.app import deps, platform_ops, telemetry
from sardar.app.config import settings
from sardar.domain.alerts import AlertThresholds, PlatformSnapshot, evaluate, own_slos, percentile
from sardar.domain.events import EventType as E
from sardar.domain.incidents import IncidentCommandService
from sardar.domain.types import Anomaly, Status

T0 = datetime(2026, 12, 4, 2, 5, tzinfo=UTC)


@pytest.fixture()
def store(tmp_path) -> SqliteStore:
    db = tmp_path / "p.db"
    migrate(db)
    return SqliteStore(db)


@pytest.fixture()
def svc(store) -> IncidentCommandService:
    return IncidentCommandService(store, store, store, FrozenClock(T0))


def anomaly(service: str, *, group_key: str | None = None, run_id: str = "RUN-0001") -> Anomaly:
    detail = {"group_key": group_key} if group_key else {}
    return Anomaly(run_id=run_id, service=service, kind="availability", signature=f"availability:{service}",
                   detected_at=T0, sli=None, detail=detail)


def snap(**kw) -> PlatformSnapshot:
    base = {"now": T0, "open_incidents": [], "worker_heartbeat_age": 2.0, "oldest_job_age": 0.0, "queue_depth": 0}
    return PlatformSnapshot(**(base | kw))


def by_name(readings):
    return {r.rule.name: r for r in readings}


# ---------------------------------------------------------------- pure rules

def test_every_alert_states_condition_window_and_recovery():
    for r in evaluate(snap()):
        assert r.rule.condition and r.rule.window and r.rule.recovery
        assert r.firing is False


def test_page_burn_fires_only_for_open_paging_incidents():
    tier = SimpleNamespace(tier=1, long_window="1h", short_window="5m", threshold=14.4, long_burn=20.0,
                           short_burn=30.0, firing=True)
    sli = SimpleNamespace(page=True, tiers=[tier], budget_remaining_ratio=0.4)
    paging = SimpleNamespace(id="INC-0001", service="payments-api", run_id="RUN-0001", status=Status.ATTRIBUTING,
                             sli=sli)
    quiet = SimpleNamespace(id="INC-0002", service="ledger", run_id="RUN-0001", status=Status.DETECTED,
                            sli=SimpleNamespace(page=False, tiers=[], budget_remaining_ratio=1.0))
    r = by_name(evaluate(snap(open_incidents=[paging, quiet])))["sli_page_burn"]
    assert r.firing and r.value == 20.0
    assert [p["incident_id"] for p in r.evidence["paging_incidents"]] == ["INC-0001"]
    assert by_name(evaluate(snap(open_incidents=[quiet])))["sli_page_burn"].firing is False


def test_dead_mans_switch_and_queue_age():
    t = AlertThresholds(stall_after_seconds=15, queue_age_seconds=60)
    assert by_name(evaluate(snap(worker_heartbeat_age=None), t))["worker_stall"].firing  # never beat
    assert by_name(evaluate(snap(worker_heartbeat_age=16), t))["worker_stall"].firing
    assert by_name(evaluate(snap(oldest_job_age=61, queue_depth=3), t))["worker_stall"].firing
    assert not by_name(evaluate(snap(worker_heartbeat_age=14, oldest_job_age=59), t))["worker_stall"].firing


def test_controller_revert_needs_the_reason_and_the_window():
    t = AlertThresholds(revert_window_seconds=900)
    revert = {"event_id": "EVT-000009", "incident_id": "INC-0001", "ts": T0 - timedelta(seconds=100),
              "type": E.SAGA_COMPENSATED, "payload": {"reason": "controller_revert", "action_id": "ACT-0001"}}
    other = revert | {"payload": {"reason": "ci_failed"}}
    old = revert | {"ts": T0 - timedelta(seconds=901)}
    assert by_name(evaluate(snap(reverts=[revert]), t))["controller_revert"].firing
    assert not by_name(evaluate(snap(reverts=[other, old]), t))["controller_revert"].firing


def test_own_slo_needs_samples_and_reports_measurement():
    few = own_slos([200] * 5, [10.0] * 5, availability_objective=0.99, latency_route="/api/incidents",
                   latency_p95_ms=300, window="1h")
    assert [s.met for s in few] == [None, None]  # not enough data is said, not guessed
    statuses = [200] * 98 + [503] * 2
    slos = own_slos(statuses, [float(i) for i in range(1, 101)], availability_objective=0.99,
                    latency_route="/api/incidents", latency_p95_ms=300, window="1h")
    avail, lat = slos
    assert avail.measured == 0.98 and avail.met is False
    assert lat.measured == 95.0 and lat.met is True and lat.method
    assert percentile([1.0, 2.0, 3.0, 4.0], 50) == 2.0 and percentile([], 95) is None


# ---------------------------------------------------------------- store + evaluation

def test_alert_fires_and_clears_once_each_with_events(store, monkeypatch):
    store.beat("worker", "w1", {})
    first = platform_ops.evaluate_alerts(store, now=datetime.now(UTC))
    assert first == []  # healthy: nothing changes, nothing is recorded
    later = datetime.now(UTC) + timedelta(seconds=30)  # heartbeat now 30 s old
    assert platform_ops.evaluate_alerts(store, now=later) == [{"alert": "worker_stall", "change": "fired"}]
    assert platform_ops.evaluate_alerts(store, now=later) == []  # second evaluator: no duplicate event
    store.beat("worker", "w1", {})
    assert platform_ops.evaluate_alerts(store, now=datetime.now(UTC)) == [{"alert": "worker_stall",
                                                                          "change": "cleared"}]
    view = {a["name"]: a for a in platform_ops.alerts_view(store)}
    stall = view["worker_stall"]
    assert stall["state"] == "clear" and stall["last_fired_at"] and stall["last_cleared_at"]
    assert [h["type"] for h in stall["history"]] == [E.ALERT_FIRED, E.ALERT_CLEARED]
    assert set(view) == {"sli_page_burn", "worker_stall", "controller_revert"}


def test_controller_revert_alert_from_recorded_events(store, svc):
    store.beat("worker", "w1", {})
    inc = svc.open(anomaly("payments-api"), "auto-agent")
    svc.record(inc.id, E.SAGA_COMPENSATED, "auto-agent", "agent",
               {"reason": "controller_revert", "action_id": "ACT-0001", "controller": "argocd"})
    changes = platform_ops.evaluate_alerts(store, now=T0 + timedelta(seconds=5))
    assert {"alert": "controller_revert", "change": "fired"} in changes
    ev = {a["name"]: a for a in store.alerts()}["controller_revert"]["evidence"]
    assert ev["reverts"][0]["action_id"] == "ACT-0001" and ev["reverts"][0]["incident_id"] == inc.id
    assert {"alert": "controller_revert", "change": "cleared"} in platform_ops.evaluate_alerts(
        store, now=T0 + timedelta(seconds=901))


# ---------------------------------------------------------------- scenario O: alert storm

def test_alert_storm_groups_into_one_incident(store, svc):
    services = [f"svc-{i:02d}" for i in range(15)]
    opened = {svc.open(anomaly(s, group_key="upstream:fx-rates-cache"), "auto-agent").id for s in services}
    assert len(opened) == 1
    (incident_id,) = opened
    related = [e for e in store.load(incident_id) if e.type == E.OBSERVATION_ADDED]
    assert len(related) == 14 and all(e.payload["related"] for e in related)
    assert sorted({e.payload["service"] for e in related}) == services[1:]
    assert len(store.list_incidents()) == 1


def test_storm_grouping_stays_inside_one_run_and_needs_a_group_key(store, svc):
    a = svc.open(anomaly("svc-a", group_key="upstream:x"), "auto-agent")
    b = svc.open(anomaly("svc-b", group_key="upstream:x", run_id="RUN-0002"), "auto-agent")
    c = svc.open(anomaly("svc-c"), "auto-agent")  # no common upstream known: its own incident
    d = svc.open(anomaly("svc-d", group_key="upstream:y"), "auto-agent")
    assert len({a.id, b.id, c.id, d.id}) == 4


# ---------------------------------------------------------------- API: request metrics and spans

@pytest.fixture()
def app_env(store, monkeypatch):
    monkeypatch.setenv("SARDAR_DB", str(store.db_path))
    settings.cache_clear()
    deps._stores.clear()
    yield store
    settings.cache_clear()
    deps._stores.clear()


def test_requests_and_spans_are_recorded_and_reported(app_env):
    from sardar.app.main import create_app

    with TestClient(create_app(background=False)) as client:
        for _ in range(25):
            assert client.get("/api/incidents").status_code == 200
        assert client.get("/api/incidents/INC-9999").status_code == 404
        telemetry.flush()
        status = client.get("/api/platform/status").json()

    api = status["api"]
    assert api["rate_per_min_5m"] >= 26 / 5
    lat = {s["name"]: s for s in api["own_slo"]}["incidents_latency_p95"]
    assert lat["samples"] >= 25 and lat["measured"] is not None and lat["met"] is not None
    routes = {r[0] for r in app_env.request_samples(datetime.now(UTC) - timedelta(minutes=1))}
    assert routes  # recorded with the instance name
    names = {s["name"] for s in app_env.recent_spans(limit=100)}
    assert "http GET /api/incidents" in names and "http GET /api/incidents/{incident_id}" in names
    assert set(status) >= {"instances", "api", "actions", "alerts", "breakers", "degraded"}


def test_platform_alerts_route_lists_three_alerts(app_env):
    from sardar.app.main import create_app

    platform_ops.evaluate_alerts(app_env)
    alerts = TestClient(create_app(background=False)).get("/api/platform/alerts").json()
    assert {a["name"] for a in alerts} == {"sli_page_burn", "worker_stall", "controller_revert"}
    assert all(a["condition"] and a["window"] and a["recovery"] for a in alerts)
