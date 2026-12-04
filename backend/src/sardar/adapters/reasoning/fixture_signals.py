"""MetricsQuery over one fixture file (owner: Omi), for offline runs such as calibration.

Compact fixtures carry ``metric_series`` (one value per window); advanced fixtures carry
72 h cumulative ``counters``, turned here into one sample per point.
"""

from __future__ import annotations

from datetime import timedelta

from sardar.adapters.traces.otlp import parse_ts
from sardar.domain.types import MetricSample


class FixtureSignals:
    def __init__(self, data: dict, run_id: str) -> None:
        self.samples: list[MetricSample] = []
        for m in data.get("metric_series", []):
            self.samples.append(
                MetricSample(
                    m["id"],
                    run_id,
                    m["name"],
                    dict(m.get("labels") or {}),
                    parse_ts(m["window_start"]),
                    parse_ts(m["window_end"]),
                    m.get("value"),
                )
            )
        window = data.get("window") or {}
        if data.get("counters") and window.get("step_seconds"):
            start, step = parse_ts(window["start"]), int(window["step_seconds"])
            for n, s in enumerate(data["counters"]):
                for i, v in enumerate(s.get("values", [])):
                    t = start + timedelta(seconds=i * step)
                    self.samples.append(
                        MetricSample(
                            f"CTR-{n}-{i}",
                            run_id,
                            s["name"],
                            dict(s.get("labels") or {}),
                            t,
                            t + timedelta(seconds=step),
                            v,
                        )
                    )

    def ids(self) -> set[str]:
        return {s.id for s in self.samples}

    def series(self, run_id, name, match, start, end):
        return [
            s
            for s in self.samples
            if s.name == name and all(s.labels.get(k) == v for k, v in (match or {}).items())
        ]

    def requests(self, run_id, start, end, service=None):
        return []

    def describe_query(self, name, match):
        return f"fixture {name} {match or ''}".strip()
