"""Pick the MetricsQuery adapter named in config/adapters.yaml (ports.metrics). Owner: Milon.

``metrics_query(choice, observe_store)`` returns the adapter for one choice; the Prometheus
URL comes from SARDAR_PROMETHEUS_URL (default http://localhost:9090, the stack in
pset_final/stack).

``SelectedObserveSource`` is what the Collect and Observe stages read (through
``RunCatalogAdapter.observe_source``) and what the SLO routers evaluate. It reads
``ports.metrics`` on every call, so switching the port in adapters.yaml takes effect on the
next run without a restart (statement §19 "swap live"):

- run facts and request observations always come from the store the replay filled
  (Prometheus has no per-request records);
- metric window samples and 72 h counters come from the selected adapter. With
  ``prometheus`` each stored series is asked of Prometheus for the same window; the sample
  ids stay the stored ones, so evidence links keep resolving, and only the values differ.

Failover (statement §14C): when Prometheus cannot answer, the store's values are served and
``served_by`` says so (``answered_by()`` keeps a failover visible even if a later read in the
same request succeeded); the open ``metrics.prometheus`` breaker already shows in /ready and
/platform/status as degraded. No data in Prometheus is not a failure: those values are
``None`` (no data), never zero and never silently replaced.
"""
from __future__ import annotations

import logging
import os
from dataclasses import replace
from datetime import datetime
from functools import lru_cache
from typing import Any

from sardar.adapters.ingest.observe_store import ObserveStore
from sardar.adapters.metrics.prometheus_metrics import MetricsUnavailable, PrometheusMetrics
from sardar.app.config import load_yaml
from sardar.domain.slo.counters import CounterSeries, Timeline
from sardar.domain.types import MetricSample

log = logging.getLogger(__name__)
CHOICES = ("fixture", "prometheus")


@lru_cache(maxsize=4)
def _prometheus(url: str, db_path: str) -> PrometheusMetrics:
    return PrometheusMetrics(url, ObserveStore(db_path))


def metrics_query(choice: str, observe: ObserveStore):
    if choice == "fixture":
        return observe
    if choice == "prometheus":
        url = os.environ.get("SARDAR_PROMETHEUS_URL", "http://localhost:9090")
        return _prometheus(url, str(observe.db_path))
    raise ValueError(f"unknown metrics adapter {choice!r} (fixture | prometheus)")


COLLECTOR_DEGRADED = "metrics_collector"


def metrics_status() -> dict[str, Any] | None:
    """Health of the selected metrics port; None when the port is ``fixture`` (nothing to check).

    With ``prometheus`` this asks Prometheus whether it still scrapes the OTel Collector
    (``up{job="otel-collector"}``). During a Collector outage Prometheus keeps answering
    with what it already holds, so reads succeed; this is what labels the degraded mode
    (R7: "stay up in a labelled degraded mode"). Never raises.
    """
    if selected_metrics_choice() != "prometheus":
        return None
    url = os.environ.get("SARDAR_PROMETHEUS_URL", "http://localhost:9090")
    return _status_client(url).status()


@lru_cache(maxsize=4)
def _status_client(url: str) -> PrometheusMetrics:
    return PrometheusMetrics(url, None)


def selected_metrics_choice() -> str:
    choice = str((load_yaml("adapters").get("ports") or {}).get("metrics", "fixture"))
    if choice not in CHOICES:
        raise ValueError(f"config/adapters.yaml: ports.metrics {choice!r} is not one of {CHOICES}")
    return choice


class SelectedObserveSource:
    """ObserveSource whose series reads go to the adapter ``ports.metrics`` names."""

    def __init__(self, store: ObserveStore, choice: str | None = None) -> None:
        self.store = store
        self._fixed = choice               # tests pin a choice; None = read adapters.yaml each call
        self.served_by = "fixture"         # who answered the last series read
        self._failed_over: str | None = None  # first failover this instance saw

    # The routers build one instance per request (slo.metrics_source), so these fields never
    # mix two requests' answers. RunCatalogAdapter keeps one long-lived instance for the
    # pipeline stages; nothing reads its served_by.

    def answered_by(self) -> str:
        """Who answered this instance's reads: a failover wins over a later success."""
        return self._failed_over or self.served_by

    @property
    def db_path(self):
        return self.store.db_path

    def choice(self) -> str:
        return self._fixed or selected_metrics_choice()

    def _prom(self) -> PrometheusMetrics | None:
        return metrics_query("prometheus", self.store) if self.choice() == "prometheus" else None

    # ---- facts and requests: always the replayed store

    def run_facts(self, run_id: str) -> dict[str, Any] | None:
        return self.store.run_facts(run_id)

    def requests(self, run_id: str, start: datetime, end: datetime, service: str | None = None) -> list:
        return self.store.requests(run_id, start, end, service)

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        return self.store.get_run(run_id)

    # ---- series: the selected adapter

    def _failover(self, exc: MetricsUnavailable) -> None:
        self.served_by = f"fixture (failover: {exc})"
        self._failed_over = self._failed_over or self.served_by
        log.warning("metrics port prometheus unavailable, serving the replayed store: %s", exc)

    def all_samples(self, run_id: str) -> list[MetricSample]:
        stored = self.store.all_samples(run_id)
        prom = self._prom()
        if prom is None:
            self.served_by = "fixture"
            return stored
        try:
            out = [replace(m, value=prom.window_value(m.name, m.labels, m.window_start, m.window_end))
                   for m in stored]
        except MetricsUnavailable as exc:
            self._failover(exc)
            return stored
        self.served_by = "prometheus"
        return out

    def counters(self, run_id: str) -> tuple[Timeline, list[CounterSeries]] | None:
        stored = self.store.counters(run_id)
        prom = self._prom()
        if prom is None or stored is None:
            self.served_by = "fixture"
            return stored
        timeline, series = stored
        # Point i of a 72 h series is stamped window.start + i*step in Prometheus (the pack's
        # counters_to_openmetrics.py backfill); the Timeline places it one step later, at the end of
        # its minute. Ask Prometheus at the fixture's own timestamps, or every value is one step off.
        try:
            out = [replace(s, values=prom.counter_values(s.name, s.labels, timeline.start,
                                                         timeline.step_seconds, timeline.points))
                   for s in series]
        except MetricsUnavailable as exc:
            self._failover(exc)
            return stored
        self.served_by = "prometheus"
        return timeline, out
