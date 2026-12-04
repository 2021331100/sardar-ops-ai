"""Pick the MetricsQuery adapter named in config/adapters.yaml (ports.metrics). Owner: Milon.

Sagor's deps can call ``metrics_query(choice, observe_store)``; the Prometheus URL comes
from SARDAR_PROMETHEUS_URL (default http://localhost:9090, the stack in pset_final/stack).
"""
from __future__ import annotations

import os
from functools import lru_cache

from sardar.adapters.ingest.observe_store import ObserveStore
from sardar.adapters.metrics.prometheus_metrics import PrometheusMetrics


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
