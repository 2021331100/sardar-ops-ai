"""R7 Prometheus adapter against a fake Prometheus HTTP API (httpx MockTransport): PromQL
text, gaps kept as None, no double counting on overlapping queries, breaker and degraded
status during a collector outage, requests served from the replay store."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from sardar.adapters.metrics.prometheus_metrics import DEGRADED, MetricsUnavailable, PrometheusMetrics
from sardar.adapters.resilience import CircuitBreaker

T0 = datetime(2026, 12, 2, 20, 0, tzinfo=UTC)
LABELS = {"__name__": "istio_requests_total", "response_flags": "UO", "destination_service": "ledger-service"}


class FakeProm:
    def __init__(self):
        self.down = False
        self.collector_up = 1
        self.calls = 0
        self.points = {int((T0 + timedelta(minutes=m)).timestamp()): str(10 * m) for m in (1, 2, 4, 5)}  # 3 = gap

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        if self.down:
            raise httpx.ConnectError("connection refused")
        q = request.url.params["query"]
        if request.url.path.endswith("/query"):
            assert q == 'up{job="otel-collector"}'
            return httpx.Response(200, json={"status": "success", "data": {"resultType": "vector", "result": [
                {"metric": {"job": "otel-collector"}, "value": [T0.timestamp(), str(self.collector_up)]}]}})
        assert q.startswith("increase(istio_requests_total{")
        start, end = float(request.url.params["start"]), float(request.url.params["end"])
        values = [[t, v] for t, v in sorted(self.points.items()) if start <= t <= end]
        return httpx.Response(200, json={"status": "success", "data": {"resultType": "matrix", "result": [
            {"metric": LABELS, "values": values}]}})


class Store:
    def requests(self, run_id, start, end, service=None):
        return [f"{run_id}:{service}"]


@pytest.fixture()
def prom():
    fake = FakeProm()
    clock = {"t": 0.0}
    breaker = CircuitBreaker("metrics.prometheus", failure_threshold=2, reset_seconds=30, now=lambda: clock["t"])
    adapter = PrometheusMetrics("http://prom:9090", Store(), breaker=breaker,
                                client=httpx.Client(transport=httpx.MockTransport(fake)))
    return adapter, fake, clock


def test_promql_text_matches_the_export_selector(prom):
    adapter, *_ = prom
    text = adapter.describe_query("istio_requests_total", {"response_flags": "UO", "route_re": ".+"})
    assert text == 'prometheus: increase(istio_requests_total{response_flags="UO",route=~".+"}[60s])'


def test_series_keeps_gaps_as_none(prom):
    adapter, *_ = prom
    rows = adapter.series("RUN-1", "istio_requests_total", {"response_flags": "UO"}, T0, T0 + timedelta(minutes=5))
    assert [r.value for r in rows] == [10.0, 20.0, None, 40.0, 50.0]
    assert rows[0].labels["response_flags"] == "UO" and "__name__" not in rows[0].labels
    assert rows[0].window_end - rows[0].window_start == timedelta(minutes=1)


def test_overlapping_queries_do_not_double_count(prom):
    adapter, *_ = prom
    a = adapter.series("RUN-1", "istio_requests_total", {}, T0, T0 + timedelta(minutes=4))
    b = adapter.series("RUN-1", "istio_requests_total", {}, T0 + timedelta(minutes=2), T0 + timedelta(minutes=5))
    merged = {s.id: s for s in a + b}
    assert len(merged) == 5 and sum(s.value or 0 for s in merged.values()) == 120.0


def test_outage_is_degraded_not_healthy_and_recovers(prom):
    adapter, fake, clock = prom
    assert adapter.status()["state"] == "ok"
    fake.down = True
    for _ in range(2):
        with pytest.raises(MetricsUnavailable):
            adapter.series("RUN-1", "istio_requests_total", {}, T0, T0 + timedelta(minutes=5))
    calls = fake.calls
    st = adapter.status()
    assert st["state"] == DEGRADED and "circuit open" in st["reason"] and fake.calls == calls   # breaker held
    fake.down = False
    clock["t"] += 31                                                                            # after 90 s outage
    assert adapter.status()["state"] == "ok"


def test_collector_target_down_is_degraded(prom):
    adapter, fake, _ = prom
    fake.collector_up = 0
    assert adapter.status()["state"] == DEGRADED


def test_requests_come_from_the_replay_store(prom):
    adapter, *_ = prom
    assert adapter.requests("RUN-1", T0, T0, "payments-api") == ["RUN-1:payments-api"]


def test_factory_swaps_by_name(tmp_path, monkeypatch):
    from sardar.adapters.ingest.observe_store import ObserveStore
    from sardar.adapters.metrics.factory import metrics_query
    store = ObserveStore(tmp_path / "x.db")
    assert metrics_query("fixture", store) is store
    monkeypatch.setenv("SARDAR_PROMETHEUS_URL", "http://prom.example:9090")
    assert isinstance(metrics_query("prometheus", store), PrometheusMetrics)
    with pytest.raises(ValueError):
        metrics_query("graphite", store)
