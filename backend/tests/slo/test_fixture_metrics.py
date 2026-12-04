"""MetricsQuery over replayed fixtures: run isolation, time and label filters, gaps kept as
None, and the request path through the port giving the same SLI as direct loading."""
from __future__ import annotations

from datetime import timedelta

import pytest
from conftest import FIXTURES

from sardar.adapters.ingest.fixture_loader import FixtureLoader
from sardar.adapters.metrics.fixture_metrics import FixtureMetrics, UnknownRun
from sardar.domain.slo.counters import increases
from sardar.domain.slo.evaluate import evaluate_requests

SERVICE = "payments-api"


@pytest.fixture(scope="module")
def loader():
    return FixtureLoader(FIXTURES)


@pytest.fixture(scope="module")
def store(loader):
    m = FixtureMetrics()
    m.register("RUN-0001", loader.load("A"))
    m.register("RUN-0002", loader.load("D"))
    timeline, series, _ = loader.load_counters("advanced/scenario-N.json")
    m.register_counters("RUN-0003", timeline, series)
    return m


def test_requests_are_per_run_and_time_bounded(store, loader):
    sc = loader.load("A")
    rows = store.requests("RUN-0001", sc.window_start, sc.window_end)
    assert len(rows) == len(sc.requests) and all(r["run_id"] == "RUN-0001" for r in rows)
    assert "request_key" in rows[0]
    half = sc.window_start + (sc.window_end - sc.window_start) / 2
    first = store.requests("RUN-0001", sc.window_start, half)
    second = store.requests("RUN-0001", half, sc.window_end)
    assert len(first) + len(second) == len(rows) and first and second
    assert store.requests("RUN-0001", sc.window_start, sc.window_end, service="no-such-service") == []
    other = store.requests("RUN-0002", sc.window_start - timedelta(days=30), sc.window_end + timedelta(days=30))
    assert other and all(r["run_id"] == "RUN-0002" for r in other)      # runs never mix


def test_sli_through_the_port_matches_direct_loading(store, loader, slo_config):
    sc = loader.load("D")
    from types import SimpleNamespace
    obs = [SimpleNamespace(**r) for r in store.requests("RUN-0002", sc.window_start, sc.window_end, SERVICE)]
    ev = evaluate_requests(obs, SERVICE, slo_config, sc.window_start, sc.window_end, sc.requests_per_second)
    assert (ev.indicator.bad, ev.indicator.total) == (1200, 30000)


def test_series_filters_by_name_labels_and_window(store, loader):
    sc = loader.load("A")
    some = sc.metrics[0]
    got = store.series("RUN-0001", some["name"], some["labels"], sc.window_start, sc.window_end)
    assert some["id"] in {m["id"] for m in got}
    assert all(m["name"] == some["name"] for m in got)
    assert store.series("RUN-0001", some["name"], some["labels"],
                        sc.window_end + timedelta(hours=1), sc.window_end + timedelta(hours=2)) == []
    assert store.series("RUN-0001", some["name"], {"no_such_label": "x"}, sc.window_start, sc.window_end) == []


def test_regex_match_and_gaps_stay_none(store, loader):
    timeline, series, _ = loader.load_counters("advanced/scenario-N.json")
    gappy = next(s for s in series if increases(s.values).gaps)
    a, b = increases(gappy.values).gaps[0]
    start, end = timeline.time_of(a) - timedelta(minutes=2), timeline.time_of(b) + timedelta(minutes=2)
    got = store.series("RUN-0003", gappy.name, gappy.labels, start, end)
    exact = [m for m in got if m["labels"] == gappy.labels]
    assert any(m["value"] is None for m in exact)                         # the gap is kept, not zeroed
    # windows are (end - step, end]; the one ending exactly at ``start`` does not overlap
    assert len(exact) == (b - a + 1) + 3
    key, value = next(iter(gappy.labels.items()))
    rx = store.series("RUN-0003", gappy.name, {f"{key}_re": f"{value[:1]}.*"}, start, end)
    assert len(rx) >= len(exact)


def test_get_and_describe_query_for_evidence(store, loader):
    sc = loader.load("A")
    some = sc.metrics[0]
    assert store.get("RUN-0001", some["id"])["value"] == some["value"]
    assert store.get("RUN-0001", "nope") is None
    text = store.describe_query("istio_requests_total", {"rollout": "canary", "route_re": ".+"})
    assert text == 'fixture: istio_requests_total{rollout="canary",route=~".+"}'


def test_unknown_run_is_an_error(store, loader):
    sc = loader.load("A")
    with pytest.raises(UnknownRun):
        store.requests("RUN-9999", sc.window_start, sc.window_end)
