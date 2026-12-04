"""MetricsQuery over replayed fixtures (CONTRACTS §4, owner: Milon).

Holds what a replay ingested for each run: the Part I request observations and metric
samples, and for Part II files the 72 h counters (one sample per series per point, the
cumulative value at the end of that minute; ``None`` = scrape gap). Until Sagor's store
lands, records live in memory and are returned as dicts with the RequestObservation /
MetricSample field names; the DB-backed version keeps this interface.

``describe_query`` gives the selector text an evidence link shows. It uses the same
selector syntax as the Prometheus export, so the fixture query and the PromQL a live
backend would run read the same.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sardar.adapters.ingest.fixture_loader import LoadedScenario
from sardar.domain.slo.counters import CounterSeries, Timeline, label_match
from sardar.domain.slo.export import selector


class UnknownRun(LookupError):
    """No data was ingested for this run id."""


@dataclass
class _RunData:
    requests: list[dict[str, Any]] = field(default_factory=list)
    samples: list[dict[str, Any]] = field(default_factory=list)


def _counter_samples(run_id: str, timeline: Timeline, series: list[CounterSeries]) -> list[dict[str, Any]]:
    step = timedelta(seconds=timeline.step_seconds)
    out = []
    for n, s in enumerate(series, start=1):
        for i, value in enumerate(s.values):
            end = timeline.time_of(i)
            out.append({
                "id": f"CTR-{n:04d}-{i:05d}", "run_id": run_id, "name": s.name, "labels": dict(s.labels),
                "window_start": end - step, "window_end": end, "value": value,
            })
    return out


class FixtureMetrics:
    """In-memory MetricsQuery; the replay registers each run's records."""

    source = "fixture"

    def __init__(self) -> None:
        self._runs: dict[str, _RunData] = {}

    # ---------- ingest ----------

    def register(self, run_id: str, scenario: LoadedScenario) -> None:
        data = self._runs.setdefault(run_id, _RunData())
        data.requests.extend({**r, "run_id": run_id, "request_key": r.get("request_key")} for r in scenario.requests)
        data.samples.extend({**m, "run_id": run_id} for m in scenario.metrics)

    def register_counters(self, run_id: str, timeline: Timeline, series: list[CounterSeries]) -> None:
        self._runs.setdefault(run_id, _RunData()).samples.extend(_counter_samples(run_id, timeline, series))

    def runs(self) -> list[str]:
        return list(self._runs)

    def _run(self, run_id: str) -> _RunData:
        try:
            return self._runs[run_id]
        except KeyError:
            raise UnknownRun(f"no telemetry ingested for run '{run_id}'") from None

    # ---------- MetricsQuery ----------

    def requests(self, run_id: str, start: datetime, end: datetime,
                 service: str | None = None) -> list[dict[str, Any]]:
        """Request observations with start <= ts < end, optionally for one service."""
        return [r for r in self._run(run_id).requests
                if start <= r["ts"] < end and (service is None or r["service"] == service)]

    def series(self, run_id: str, name: str, match: dict[str, str],
               start: datetime, end: datetime) -> list[dict[str, Any]]:
        """Samples of ``name`` whose labels match and whose window overlaps [start, end).

        ``match`` keys ending in ``_re`` are full regular expressions (as in config/slo.yaml).
        Gaps come back as ``value=None``; they are never dropped or turned into zero.
        """
        return [m for m in self._run(run_id).samples
                if m["name"] == name and label_match(m["labels"], match)
                and m["window_end"] > start and m["window_start"] < end]

    def get(self, run_id: str, sample_id: str) -> dict[str, Any] | None:
        """One stored sample by id; evidence links resolve through this."""
        return next((m for m in self._run(run_id).samples if m["id"] == sample_id), None)

    def describe_query(self, name: str, match: dict[str, str]) -> str:
        return f"{self.source}: {name}{selector(match)}"
