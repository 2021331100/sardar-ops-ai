"""Cumulative counters at a fixed step (R8): increases, resets and scrape gaps.

Point ``i`` is the counter value scraped at ``start + (i + 1) * step`` (the first point
already holds one step of traffic). ``None`` is a scrape gap. Rules, as Prometheus applies
them to counters:

* a value lower than the previous one is a reset: the increase is the new value itself
* a gap is never read as zero; the first point after it carries the increase over the gap
* a point with no earlier value has no known increase
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any


@dataclass(frozen=True)
class CounterSeries:
    name: str
    labels: dict[str, str]
    values: tuple[float | None, ...]
    kind: str = "counter"          # counter | gauge


@dataclass(frozen=True)
class Timeline:
    start: datetime
    step_seconds: int
    points: int

    def time_of(self, index: int) -> datetime:
        return self.start + timedelta(seconds=self.step_seconds * (index + 1))

    def steps(self, window: timedelta) -> int:
        return max(1, int(window.total_seconds() // self.step_seconds))


@dataclass(frozen=True)
class Increases:
    """Per-point increases of one series; ``None`` where unknown (gap or first point)."""
    deltas: tuple[float | None, ...]
    resets: tuple[int, ...]
    gaps: tuple[tuple[int, int], ...]      # inclusive point ranges with no value


def increases(values: tuple[float | None, ...] | list[float | None]) -> Increases:
    out: list[float | None] = []
    resets: list[int] = []
    gaps: list[tuple[int, int]] = []
    prev: float | None = None
    gap_start: int | None = None
    for i, v in enumerate(values):
        if v is None:
            out.append(None)
            if gap_start is None:
                gap_start = i
            continue
        if gap_start is not None:
            gaps.append((gap_start, i - 1))
            gap_start = None
        if prev is None:
            out.append(None)
        elif v < prev:
            resets.append(i)
            out.append(float(v))
        else:
            out.append(float(v - prev))
        prev = v
    if gap_start is not None:
        gaps.append((gap_start, len(values) - 1))
    return Increases(tuple(out), tuple(resets), tuple(gaps))


def label_match(labels: dict[str, str], match: dict[str, str], without: tuple[str, ...] = ()) -> bool:
    """Exact label values, ``name_re`` keys as full regular expressions, and no ``without`` labels."""
    for key, want in match.items():
        if key.endswith("_re"):
            if not re.fullmatch(str(want), str(labels.get(key[:-3], ""))):
                return False
        elif str(labels.get(key)) != str(want):
            return False
    return not any(k in labels for k in without)


def parse_counters(raw: list[dict[str, Any]]) -> list[CounterSeries]:
    return [
        CounterSeries(
            name=str(c["name"]),
            labels={str(k): str(v) for k, v in (c.get("labels") or {}).items()},
            values=tuple(None if v is None else float(v) for v in c.get("values") or []),
            kind=str(c.get("type", "counter")),
        )
        for c in raw
    ]


@dataclass(frozen=True)
class SeriesHealth:
    series: str
    resets: tuple[int, ...]
    gaps: tuple[tuple[int, int], ...]


def scan_counters(series: list[CounterSeries]) -> list[SeriesHealth]:
    """Every counter reset and scrape gap, per series, for the evaluator's evidence and the UI."""
    out = []
    for s in series:
        if s.kind != "counter":
            continue
        inc = increases(s.values)
        if inc.resets or inc.gaps:
            labels = ",".join(f'{k}="{v}"' for k, v in sorted(s.labels.items()))
            out.append(SeriesHealth(f"{s.name}{{{labels}}}", inc.resets, inc.gaps))
    return out
