"""MetricsQuery over Prometheus (R7, CONTRACTS §4). Owner: Milon.

``config/adapters.yaml: ports.metrics: prometheus`` swaps this in for the fixture store:
series come from PromQL ``query_range`` against the stack in ``pset_final/stack``; request
records have no Prometheus equivalent, so ``requests`` delegates to the store the replay
filled (the same rows the fixture adapter serves), and the SLI is the same either way.

Resilience: every HTTP call goes through Sagor's CircuitBreaker. When Prometheus or the
Collector is down, ``status()`` reports ``degraded: collector unavailable`` and queries
raise ``MetricsUnavailable`` instead of returning an empty (falsely healthy) answer.

No double counting after an outage: samples are keyed by (series labels, step end), so
re-querying an overlapping range returns each point once; a missing step is a gap
(``value=None``), never zero.
"""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from sardar.adapters.resilience import BreakerOpen, CircuitBreaker
from sardar.adapters.resilience import breaker as shared_breaker
from sardar.domain.slo.export import selector
from sardar.domain.types import MetricSample, RequestObservation

DEGRADED = "degraded: collector unavailable"
# A local Prometheus answers in milliseconds. A short timeout keeps an unreachable one from
# holding a run: each failing call waits at most this long, and the breaker opens after three.
TIMEOUT = httpx.Timeout(2.0, connect=0.5)


class MetricsUnavailable(RuntimeError):
    """Prometheus could not answer; the caller must not treat this as 'no errors'."""


def _series_key(labels: dict[str, str]) -> str:
    return hashlib.sha1(json.dumps(labels, sort_keys=True).encode()).hexdigest()[:10]


class PrometheusMetrics:
    source = "prometheus"

    def __init__(self, base_url: str, fallback_requests: Any, *, step_seconds: int = 60, timeout: httpx.Timeout | float = TIMEOUT,
                 collector_job: str = "otel-collector", breaker: CircuitBreaker | None = None,
                 client: httpx.Client | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.fallback = fallback_requests          # anything with .requests(run_id, start, end, service)
        self.step = step_seconds
        self.collector_job = collector_job
        # shared registry, so an open breaker shows in /ready and /platform/status "degraded"
        self.breaker = breaker or shared_breaker("metrics.prometheus", failure_threshold=3, reset_seconds=30)
        self._client = client or httpx.Client(timeout=timeout)
        self._seen: dict[tuple[str, str, str], MetricSample] = {}

    # ---------------------------------------------------------------- HTTP

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        def call() -> dict[str, Any]:
            r = self._client.get(f"{self.base_url}{path}", params=params)
            r.raise_for_status()
            body = r.json()
            if body.get("status") != "success":
                raise MetricsUnavailable(f"prometheus error: {body.get('error', 'unknown')}")
            return body["data"]

        try:
            return self.breaker.call(call)
        except BreakerOpen as exc:
            raise MetricsUnavailable(f"{DEGRADED} (circuit open)") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise MetricsUnavailable(f"{DEGRADED}: {exc}") from exc

    # ---------------------------------------------------------------- MetricsQuery

    def requests(self, run_id: str, start: datetime, end: datetime,
                 service: str | None = None) -> list[RequestObservation]:
        return self.fallback.requests(run_id, start, end, service)

    def promql(self, name: str, match: dict[str, str]) -> str:
        return f"increase({name}{selector(match)}[{self.step}s])"

    def describe_query(self, name: str, match: dict[str, str]) -> str:
        return f"{self.source}: {self.promql(name, match)}"

    def series(self, run_id: str, name: str, match: dict[str, str],
               start: datetime, end: datetime) -> list[MetricSample]:
        data = self._get("/api/v1/query_range", {
            "query": self.promql(name, match),
            "start": start.timestamp(), "end": end.timestamp(), "step": self.step,
        })
        out: list[MetricSample] = []
        step = timedelta(seconds=self.step)
        n_steps = max(1, int((end - start).total_seconds() // self.step))
        for result in data.get("result", []):
            labels = {k: str(v) for k, v in result.get("metric", {}).items() if k != "__name__"}
            key = _series_key(labels)
            got = {int(float(t)): v for t, v in result.get("values", [])}
            for i in range(1, n_steps + 1):
                w_end = start + step * i
                ts = int(w_end.timestamp())
                raw = got.get(ts)
                value = None if raw is None or raw == "NaN" else float(raw)
                seen_key = (run_id, key, w_end.isoformat())
                sample = self._seen.get(seen_key)
                if sample is None or (sample.value is None and value is not None):
                    sample = MetricSample(id=f"PROM-{key}-{ts}", run_id=run_id, name=name, labels=labels,
                                          window_start=w_end - step, window_end=w_end, value=value)
                    self._seen[seen_key] = sample
                out.append(sample)
        return out

    # ---------------------------------------------------------------- ObserveSource reads (R7 swap)

    @staticmethod
    def _is_counter(name: str) -> bool:
        return name.endswith(("_total", "_count", "_sum", "_bucket"))

    def window_value(self, name: str, labels: dict[str, str], start: datetime, end: datetime) -> float | None:
        """The same measurement a stored window sample holds, asked of Prometheus at ``end``:
        the increase over [start, end] for a counter, the last value for a gauge. No series
        matched is ``None`` (no data), never zero."""
        seconds = max(1, int((end - start).total_seconds()))
        fn = "increase" if self._is_counter(name) else "last_over_time"
        data = self._get("/api/v1/query", {"query": f"sum({fn}({name}{selector(labels)}[{seconds}s]))",
                                           "time": end.timestamp()})
        result = data.get("result", [])
        if not result:
            return None
        raw = result[0].get("value", [None, None])[1]
        return None if raw in (None, "NaN") else float(raw)

    def counter_values(self, name: str, labels: dict[str, str], first: datetime, step_seconds: int,
                       points: int) -> tuple[float | None, ...]:
        """One value per timeline point (the raw cumulative value, so the evaluator still sees
        counter resets). ``first`` is the timestamp of point 0 in Prometheus.

        ``last_over_time`` over one step keeps a scrape gap as ``None`` instead of the five-minute
        lookback filling it with the previous value. The range is one second shorter than the step:
        Prometheus 2.x ranges include both ends, so ``[60s]`` at a gap would still pick up the
        sample one step earlier and hide the gap."""
        last = first + timedelta(seconds=step_seconds * (points - 1))
        data = self._get("/api/v1/query_range", {
            "query": f"last_over_time({name}{selector(labels)}[{max(1, step_seconds - 1)}s])",
            "start": first.timestamp(), "end": last.timestamp(), "step": step_seconds,
        })
        got: dict[int, float | None] = {}
        for result in data.get("result", [])[:1]:          # exact labels: one series
            for t, v in result.get("values", []):
                got[int(round(float(t)))] = None if v == "NaN" else float(v)
        base = int(round(first.timestamp()))
        return tuple(got.get(base + i * step_seconds) for i in range(points))

    # ---------------------------------------------------------------- health

    def status(self) -> dict[str, Any]:
        """ok, or ``degraded: collector unavailable`` with the reason; never raises."""
        try:
            data = self._get("/api/v1/query", {"query": f'up{{job="{self.collector_job}"}}'})
        except MetricsUnavailable as exc:
            return {"state": DEGRADED, "reason": str(exc), "breaker": self.breaker.snapshot(),
                    "checked_at": datetime.now(UTC).isoformat()}
        values = [float(r["value"][1]) for r in data.get("result", [])]
        state = "ok" if values and all(v >= 1 for v in values) else DEGRADED
        reason = "collector scraped" if state == "ok" else "collector target is down or not scraped"
        return {"state": state, "reason": reason, "breaker": self.breaker.snapshot(),
                "checked_at": datetime.now(UTC).isoformat()}
