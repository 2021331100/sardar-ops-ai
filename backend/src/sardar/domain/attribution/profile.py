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

from dataclasses import dataclass, field
from typing import Any

from ..correlate.join import CorrelationBundle, dominant
from ..correlate.labels import normalise_service
from .classify import ModeTally, classify


@dataclass
class FailureProfile:
    tally: ModeTally = field(default_factory=ModeTally)
    callees: dict[str, int] = field(default_factory=dict)
    path: str = ""
    notes: list[str] = field(default_factory=list)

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


def profile_from_counters(series: list[Any], last_points: int, name: str = "istio_requests_total") -> FailureProfile:
    """Profile the last ``last_points`` samples of request counters."""
    prof = FailureProfile(path="metrics")
    resets = gaps = 0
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
        if inc <= 0:
            continue
        fc = classify(labels.get("response_code"), labels.get("response_flags"), labels.get("reporter"))
        if fc.mode == "none":
            continue
        prof.tally.add(fc, round(inc))
        if str(labels.get("reporter", "")).lower() in ("source", "waypoint"):
            dest = normalise_service(labels.get("destination_service"))
            if dest:
                prof.count_callee(dest, round(inc))
    if resets:
        prof.notes.append(f"{resets} counter reset(s) handled")
    if gaps:
        prof.notes.append(f"{gaps} missing sample(s) (scrape gap) skipped")
    return prof
