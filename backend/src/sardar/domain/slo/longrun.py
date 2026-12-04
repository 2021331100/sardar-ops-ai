"""R8: SLOs over 72 h of 1-minute counters, with every tier on real long windows.

Each indicator is configured in slo.yaml (``long_window.slis``):

* ``ratio``   - bad / total from one counter family (availability, per merchant, per route)
* ``latency`` - share of requests at or under a histogram bucket (``le``)

Budgeting is per indicator: ``occurrences`` counts requests; ``timeslices`` counts minutes,
a minute being good when its good share reaches ``timeslice_good_ratio``. Both are
computed every time so the UI can show them side by side.

Windows with a scrape gap are evaluated on the minutes that have data and say so; when the
latest point has no data the result carries a no-data alert instead of a burn.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from sardar.domain.slo.burn import WindowBurn, burn_rate, parse_duration
from sardar.domain.slo.config import LadderTier, SloConfigError
from sardar.domain.slo.counters import CounterSeries, Timeline, increases, label_match

METHODS = ("occurrences", "timeslices")


# ---------- configuration ----------

@dataclass(frozen=True)
class LongSliSpec:
    id: str
    kind: str                         # ratio | latency
    metric: str
    match: dict[str, str]
    without: tuple[str, ...]
    bad: dict[str, str]               # ratio: selector for bad series
    group_by: str | None              # one indicator per value of this label
    threshold_le: str | None          # latency: bucket that counts as good
    objective: float
    budgeting_method: str
    timeslice_good_ratio: float
    min_requests: int                 # low-traffic guard per long window
    window_days: int
    description: str = ""
    total_match: dict[str, str] | None = None    # ratio: denominator selector when it differs from ``match``
    total_without: tuple[str, ...] = ()
    scope: str = "user"                          # user | internal (an internal dependency, not the user SLO)
    assumption: str = ""                         # stated wherever the indicator is shown


def parse_long_slis(raw: dict[str, Any] | None) -> list[LongSliSpec]:
    out: list[LongSliSpec] = []
    for i, item in enumerate((raw or {}).get("slis") or []):
        where = f"long_window.slis[{i}]"
        kind = str(item.get("kind", "ratio"))
        if kind not in ("ratio", "latency"):
            raise SloConfigError(f"{where}.kind must be ratio or latency")
        method = str(item.get("budgeting_method", "occurrences"))
        if method not in METHODS:
            raise SloConfigError(f"{where}.budgeting_method must be one of {METHODS}")
        objective = float(item.get("objective", 0))
        if not 0 < objective < 1:
            raise SloConfigError(f"{where}.objective must be between 0 and 1")
        if kind == "latency" and not item.get("threshold_le"):
            raise SloConfigError(f"{where}.threshold_le is required for a latency indicator")
        if kind == "ratio" and not item.get("bad"):
            raise SloConfigError(f"{where}.bad is required for a ratio indicator")
        scope = str(item.get("scope", "user"))
        if scope not in ("user", "internal"):
            raise SloConfigError(f"{where}.scope must be user or internal")
        if item.get("total_match") is not None and kind != "ratio":
            raise SloConfigError(f"{where}.total_match applies to ratio indicators only")
        out.append(LongSliSpec(
            id=str(item["id"]),
            kind=kind,
            metric=str(item["metric"]),
            match={str(k): str(v) for k, v in (item.get("match") or {}).items()},
            without=tuple(item.get("without") or ()),
            bad={str(k): str(v) for k, v in (item.get("bad") or {}).items()},
            group_by=item.get("group_by"),
            threshold_le=None if item.get("threshold_le") is None else str(item["threshold_le"]),
            objective=objective,
            budgeting_method=method,
            timeslice_good_ratio=float(item.get("timeslice_good_ratio", 0.9)),
            min_requests=int(item.get("min_requests", 0)),
            window_days=int(item.get("window_days", 30)),
            description=str(item.get("description", "")),
            total_match=None if item.get("total_match") is None
            else {str(k): str(v) for k, v in item["total_match"].items()},
            total_without=tuple(item.get("total_without") or ()),
            scope=scope,
            assumption=str(item.get("assumption", "")),
        ))
    return out


# ---------- aggregation into per-minute good/total ----------

@dataclass(frozen=True)
class MinuteSeries:
    """Per-point totals for one indicator (and one group value)."""
    total: tuple[float | None, ...]
    bad: tuple[float | None, ...]
    resets: tuple[tuple[str, int], ...]           # (series description, point)
    gaps: tuple[tuple[int, int], ...]             # point ranges where every series had no value

    def prefix(self, values: tuple[float | None, ...]) -> list[float]:
        acc, out = 0.0, [0.0]
        for v in values:
            acc += v or 0.0
            out.append(acc)
        return out


def _describe(s: CounterSeries) -> str:
    return s.name + "{" + ",".join(f'{k}="{v}"' for k, v in sorted(s.labels.items())) + "}"


def _sum_points(series: list[CounterSeries], points: int) -> tuple[list[float | None], list[tuple[str, int]],
                                                                     list[bool]]:
    total: list[float | None] = [None] * points
    present = [False] * points
    resets: list[tuple[str, int]] = []
    for s in series:
        inc = increases(s.values)
        resets.extend((_describe(s), r) for r in inc.resets)
        for i, d in enumerate(inc.deltas[:points]):
            if s.values[i] is not None:
                present[i] = True
            if d is not None:
                total[i] = (total[i] or 0.0) + d
    return total, resets, present


def _ranges(missing: list[bool]) -> tuple[tuple[int, int], ...]:
    out, start = [], None
    for i, m in enumerate(missing):
        if m and start is None:
            start = i
        elif not m and start is not None:
            out.append((start, i - 1))
            start = None
    if start is not None:
        out.append((start, len(missing) - 1))
    return tuple(out)


def build_minutes(series: Iterable[CounterSeries], spec: LongSliSpec, points: int,
                  group: str | None = None) -> MinuteSeries | None:
    rows = [s for s in series if s.name == spec.metric and s.kind == "counter"
            and label_match(s.labels, spec.match, spec.without)
            and (group is None or s.labels.get(spec.group_by or "") == group)]
    if spec.kind == "latency":
        rows = [s for s in rows if "le" in s.labels]
        good_rows = [s for s in rows if s.labels["le"] == spec.threshold_le]
        all_rows = [s for s in rows if s.labels["le"] == "+Inf"]
        if not all_rows:
            return None
        total, resets, present = _sum_points(all_rows, points)
        good, r2, _ = _sum_points(good_rows, points)
        bad = [None if t is None else max(0.0, t - min(t, g or 0.0)) for t, g in zip(total, good, strict=True)]
        resets += r2
    elif spec.total_match is not None:
        # The bad side and the denominator come from different series (e.g. the source
        # reporter exports only failed upstream attempts); the denominator is not grouped.
        bad_rows = [s for s in rows if label_match(s.labels, spec.bad)]
        total_rows = [s for s in series if s.name == spec.metric and s.kind == "counter"
                      and label_match(s.labels, spec.total_match, spec.total_without)]
        if not bad_rows or not total_rows:
            return None
        total, resets, present = _sum_points(total_rows, points)
        bad, r2, _ = _sum_points(bad_rows, points)
        bad = [None if t is None else min(t, b or 0.0) for t, b in zip(total, bad, strict=True)]
        resets += r2
    else:
        if not rows:
            return None
        total, resets, present = _sum_points(rows, points)
        bad_rows = [s for s in rows if label_match(s.labels, spec.bad)]
        bad, r2, _ = _sum_points(bad_rows, points)
        bad = [None if t is None else (b or 0.0) for t, b in zip(total, bad, strict=True)]
    return MinuteSeries(tuple(total), tuple(bad), tuple(resets), _ranges([not p for p in present]))


# ---------- evaluation ----------

@dataclass(frozen=True)
class NoData:
    since: int            # first missing point
    message: str


@dataclass(frozen=True)
class LongTier:
    tier: int
    long_window: str
    short_window: str
    threshold: float
    action: str
    long: WindowBurn
    short: WindowBurn
    low_traffic: bool

    @property
    def firing(self) -> bool:
        return (not self.low_traffic and self.long.burn is not None and self.short.burn is not None
                and self.long.burn >= self.threshold and self.short.burn >= self.threshold)


@dataclass(frozen=True)
class MethodView:
    method: str
    good: float
    total: float
    allowed_bad: float       # over the configured window_days, scaled from observed traffic/time
    consumed_ratio: float

    @property
    def sli(self) -> float:
        return self.good / self.total if self.total else 1.0


@dataclass(frozen=True)
class LongSliResult:
    sli_id: str
    group: str | None
    at_point: int
    method: str
    objective: float
    tiers: tuple[LongTier, ...]
    no_data: NoData | None
    views: dict[str, MethodView]
    resets: tuple[tuple[str, int], ...]
    gaps: tuple[tuple[int, int], ...]
    notes: tuple[str, ...] = field(default=())

    @property
    def firing_tiers(self) -> tuple[LongTier, ...]:
        return tuple(t for t in self.tiers if t.firing)

    @property
    def page(self) -> bool:
        return self.no_data is None and any(t.action == "page" for t in self.firing_tiers)


class _Window:
    def __init__(self, minutes: MinuteSeries, spec: LongSliSpec) -> None:
        self.spec = spec
        good_share = [None if t is None or t <= 0 else 1 - (b or 0) / t
                      for t, b in zip(minutes.total, minutes.bad, strict=True)]
        self.slice_total = tuple(None if g is None else 1.0 for g in good_share)
        self.slice_bad = tuple(None if g is None else float(g < spec.timeslice_good_ratio) for g in good_share)
        valid = tuple(None if t is None else 1.0 for t in minutes.total)
        self.p_total = minutes.prefix(minutes.total)
        self.p_bad = minutes.prefix(minutes.bad)
        self.p_valid = minutes.prefix(valid)
        self.p_slice_total = minutes.prefix(self.slice_total)
        self.p_slice_bad = minutes.prefix(self.slice_bad)

    @staticmethod
    def _span(prefix: list[float], end: int, steps: int) -> float:
        lo = max(0, end + 1 - steps)
        return prefix[end + 1] - prefix[lo]

    def burn(self, end: int, window: str, steps: int, method: str) -> tuple[WindowBurn, float]:
        valid = self._span(self.p_valid, end, steps)
        requests = self._span(self.p_total, end, steps)
        if method == "timeslices":
            total = self._span(self.p_slice_total, end, steps)
            bad = self._span(self.p_slice_bad, end, steps)
        else:
            total, bad = requests, self._span(self.p_bad, end, steps)
        coverage = valid / steps if steps else 0.0
        note = None
        if coverage < 1.0:
            missing = steps - int(valid)
            note = f"{window}: {missing} of {steps} points have no data (scrape gap or before the data); not counted"
        rate = bad / total if total else None
        return WindowBurn(window=window, total=int(total), bad=int(bad), error_rate=rate,
                          burn=None if rate is None else burn_rate(rate, self.spec.objective),
                          coverage=coverage, assumption=note), requests


def _view(method: str, w: _Window, end: int, timeline: Timeline, spec: LongSliSpec) -> MethodView:
    steps = end + 1
    if method == "timeslices":
        total = _Window._span(w.p_slice_total, end, steps)
        bad = _Window._span(w.p_slice_bad, end, steps)
        allowed = (1 - spec.objective) * spec.window_days * 86_400 / timeline.step_seconds
    else:
        total = _Window._span(w.p_total, end, steps)
        bad = _Window._span(w.p_bad, end, steps)
        observed_seconds = steps * timeline.step_seconds
        expected = total * (spec.window_days * 86_400 / observed_seconds) if observed_seconds else 0.0
        allowed = (1 - spec.objective) * expected
    return MethodView(method, total - bad, total, allowed, bad / allowed if allowed else 0.0)


class LongEvaluator:
    """Builds per-minute totals once, then evaluates any point cheaply (prefix sums)."""

    def __init__(self, series: list[CounterSeries], timeline: Timeline, spec: LongSliSpec,
                 ladder: tuple[LadderTier, ...]) -> None:
        self.timeline, self.spec, self.ladder = timeline, spec, ladder
        groups: list[str | None] = [None]
        if spec.group_by:
            groups = sorted({s.labels[spec.group_by] for s in series
                             if s.name == spec.metric and spec.group_by in s.labels
                             and label_match(s.labels, spec.match, spec.without)})
        self.groups: dict[str | None, tuple[MinuteSeries, _Window]] = {}
        for group in groups:
            minutes = build_minutes(series, spec, timeline.points, group)
            if minutes is not None:
                self.groups[group] = (minutes, _Window(minutes, spec))
        self._steps = [(t, timeline.steps(parse_duration(t.long)), timeline.steps(parse_duration(t.short)))
                       for t in ladder]

    def at(self, end: int | None = None) -> list[LongSliResult]:
        end = self.timeline.points - 1 if end is None else end
        return [self._one(g, m, w, end) for g, (m, w) in self.groups.items()]

    def _one(self, group: str | None, minutes: MinuteSeries, w: _Window, end: int) -> LongSliResult:
        spec, timeline = self.spec, self.timeline
        no_data = None
        gap = next((g for g in minutes.gaps if g[0] <= end <= g[1]), None)
        if gap is not None:
            since = gap[0]
            no_data = NoData(since, f"no data since {timeline.time_of(since).isoformat()}: "
                                    "scrape gap; the indicator is not evaluated as healthy")
        tiers = []
        for t, long_steps, short_steps in self._steps:
            lb, long_requests = w.burn(end, t.long, long_steps, spec.budgeting_method)
            sb, short_requests = w.burn(end, t.short, short_steps, spec.budgeting_method)
            tiers.append(LongTier(t.tier, t.long, t.short, t.factor, t.action, lb, sb,
                                  low_traffic=min(long_requests, short_requests) < spec.min_requests))
        notes = []
        if any(t.low_traffic for t in tiers):
            notes.append(f"insufficient traffic (fewer than {spec.min_requests} requests) on some windows; "
                         "no burn alert there")
        return LongSliResult(
            sli_id=spec.id, group=group, at_point=end, method=spec.budgeting_method,
            objective=spec.objective, tiers=tuple(tiers), no_data=no_data,
            views={m: _view(m, w, end, timeline, spec) for m in METHODS},
            resets=minutes.resets, gaps=minutes.gaps, notes=tuple(notes),
        )

    def first_page(self, group: str | None = None) -> int | None:
        """Earliest point at which the indicator pages (e.g. latency before the first 503)."""
        if group not in self.groups:
            return None
        minutes, w = self.groups[group]
        for k in range(self.timeline.points):
            if self._one(group, minutes, w, k).page:
                return k
        return None

    def alert_timeline(self, group: str | None = None) -> list[tuple[str, int, int | None]]:
        """(kind, fired at, cleared at or None) for page and no-data alerts, from the stored points."""
        if group not in self.groups:
            return []
        minutes, w = self.groups[group]
        events: list[tuple[str, int, int | None]] = []
        open_: dict[str, int] = {}
        for k in range(self.timeline.points):
            r = self._one(group, minutes, w, k)
            for kind, on in (("page", r.page), ("no_data", r.no_data is not None)):
                if on and kind not in open_:
                    open_[kind] = k
                elif not on and kind in open_:
                    events.append((kind, open_.pop(kind), k))
        events.extend((kind, k, None) for kind, k in open_.items())
        return sorted(events, key=lambda e: e[1])


def evaluate_long(series: list[CounterSeries], timeline: Timeline, spec: LongSliSpec,
                  ladder: tuple[LadderTier, ...], at_point: int | None = None) -> list[LongSliResult]:
    return LongEvaluator(series, timeline, spec, ladder).at(at_point)
