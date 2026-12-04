"""Failure profile: how many failures of each mode, at which reporter, to which callee.

Two independent paths reach the same profile (statement section 14C, A.3):

* ``profile_from_calls``: failing CLIENT spans (reporter = source) and, only when the
  request reached it, the callee's own SERVER span (reporter = destination). The
  caller's SERVER span is never counted as the destination: payments-api returning
  503 to the edge says nothing about what ledger-service did.
* ``profile_from_counters``: ``istio_requests_total``-style cumulative counters labelled
  by ``reporter, response_code, response_flags, destination_service``. Increases are
  computed with counter-reset and scrape-gap handling.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from ..correlate.join import CorrelationBundle, dominant
from ..correlate.labels import normalise_service
from .classify import ModeTally, classify

# A window is "failing" when its failing share is clearly above the period just before it:
# at least ELEVATED_MIN_DELTA higher (0.1 percentage points), and higher by at least
# ELEVATED_MIN_Z standard errors (two-proportion test against the baseline share), so a
# 5% -> 8% rise counts while noise on a low baseline does not.
ELEVATED_MIN_DELTA = 0.001
ELEVATED_MIN_Z = 3.0
# the baseline is the period just before the window, at most this many windows long
BASELINE_WINDOWS = 6


@dataclass
class FailureProfile:
    tally: ModeTally = field(default_factory=ModeTally)
    callees: dict[str, int] = field(default_factory=dict)
    path: str = ""
    notes: list[str] = field(default_factory=list)
    # failing share of requests in the failing window and in the earlier part of the same series;
    # baseline_rate is None when the data holds no earlier period to compare with
    window_rate: float | None = None
    baseline_rate: float | None = None
    window_requests: float = 0.0  # requests behind window_rate, for the significance test

    def elevated(self) -> bool | None:
        """True when the window fails clearly more than before; None when there is nothing to compare."""
        if self.window_rate is None or self.baseline_rate is None:
            return None
        p1, p0 = self.window_rate, self.baseline_rate
        if p1 - p0 < ELEVATED_MIN_DELTA:
            return False
        n = max(self.window_requests, 1.0)
        stderr = math.sqrt(max(p0 * (1 - p0), 1e-12) / n)
        return (p1 - p0) / stderr >= ELEVATED_MIN_Z

    @property
    def mode(self) -> str | None:
        return self.tally.dominant()

    def callee(self) -> str | None:
        return dominant(self.callees)

    def count_callee(self, name: str, n: int) -> None:
        self.callees[name] = self.callees.get(name, 0) + n


def profile_from_calls(bundle: CorrelationBundle) -> FailureProfile:
    prof = FailureProfile(path="traces")
    for call in bundle.failing_calls:
        fc = classify(call.status, call.response_flags, "source")
        prof.tally.add(fc)
        if call.callee:
            prof.count_callee(call.callee, 1)
        if call.reached_callee:
            dest = classify(call.callee_status, call.callee_flags, "destination")
            prof.tally.add(dest)
    if bundle.orphan_client_spans:
        prof.notes.append(
            f"{len(bundle.orphan_client_spans)} failing client span(s) have no callee SERVER span: "
            "the requests did not reach the callee")
    return prof


def counter_increase(values: list[float | None]) -> tuple[float, int, int]:
    """Increase of a cumulative counter; returns (increase, resets, gaps).

    A drop is a reset: the new value counts from zero. ``None`` is a scrape gap:
    the next real sample is compared with the last real one, so nothing is
    double-counted or lost.
    """
    total = 0.0
    resets = gaps = 0
    last: float | None = None
    for v in values:
        if v is None:
            gaps += 1
            continue
        if last is not None:
            if v >= last:
                total += v - last
            else:
                resets += 1
                total += v
        last = v
    return total, resets, gaps


def _onset(values: list[float | None]) -> int | None:
    """Position of the first sample at which a cumulative counter rose (a reset counts as a rise)."""
    last: float | None = None
    for i, v in enumerate(values):
        if v is None:
            continue
        if last is not None and (v > last or 0 < v < last):
            return i
        last = v
    return None


def profile_from_counters(series: list[Any], last_points: int, name: str = "istio_requests_total") -> FailureProfile:
    """Profile the last ``last_points`` samples of request counters."""
    prof = FailureProfile(path="metrics")
    resets = gaps = 0
    # [requests, failures]: every series in the window; and, for the comparison, only the
    # series that also have a baseline, so both shares are over the same set of series
    totals = {"window": [0.0, 0.0], "compared": [0.0, 0.0], "before": [0.0, 0.0]}
    onsets: list[tuple[Any, str | None, int | None]] = []  # (class, destination, first rise in the window)
    for s in series:
        s_name = s.get("name") if isinstance(s, dict) else getattr(s, "name", None)
        if s_name != name:
            continue
        labels = (s.get("labels") if isinstance(s, dict) else getattr(s, "labels", {})) or {}
        values = (s.get("values") if isinstance(s, dict) else getattr(s, "values", [])) or []
        window = values[-(last_points + 1):] if last_points > 0 else values
        inc, r, g = counter_increase(window)
        resets += r
        gaps += g
        fc = classify(labels.get("response_code"), labels.get("response_flags"), labels.get("reporter"))
        failing = fc.mode != "none"
        totals["window"][0] += max(inc, 0)
        totals["window"][1] += max(inc, 0) if failing else 0
        if last_points > 0 and len(values) > 2 * (last_points + 1):
            # the period just before the window, bounded so a much older regime does not dilute it
            start = max(0, len(values) - (BASELINE_WINDOWS + 1) * last_points - 1)
            before, _, _ = counter_increase(values[start : -last_points])
            totals["before"][0] += max(before, 0)
            totals["before"][1] += max(before, 0) if failing else 0
            totals["compared"][0] += max(inc, 0)
            totals["compared"][1] += max(inc, 0) if failing else 0
        if inc <= 0 or not failing:
            continue
        prof.tally.add(fc, round(inc))
        onsets.append((fc, normalise_service(labels.get("destination_service")), _onset(window)))
        if str(labels.get("reporter", "")).lower() in ("source", "waypoint"):
            dest = normalise_service(labels.get("destination_service"))
            if dest:
                prof.count_callee(dest, round(inc))
    # which failure started first is compared only over the calls to the failing callee
    callee = prof.callee()
    for fc, dest, at in onsets:
        if at is not None and dest is not None and dest == callee:
            key = (fc.mode, fc.reporter or "unknown")
            prof.tally.onset[key] = min(at, prof.tally.onset.get(key, at))
    if totals["before"][0] > 0 and totals["compared"][0] > 0:
        prof.window_rate = totals["compared"][1] / totals["compared"][0]
        prof.window_requests = totals["compared"][0]
        prof.baseline_rate = totals["before"][1] / totals["before"][0]
    elif totals["window"][0] > 0:
        prof.window_rate = totals["window"][1] / totals["window"][0]
        prof.window_requests = totals["window"][0]
    if resets:
        prof.notes.append(f"{resets} counter reset(s) handled")
    if gaps:
        prof.notes.append(f"{gaps} missing sample(s) (scrape gap) skipped")
    return prof
