"""Metastable retry storms in a run's own counters (R12, scenario family M). Owner: Ebratul.

A storm is visible in the fixture when a Git change was already reverted inside the window (a later
Git change on the same file and field puts the previous value back) and the upstream behind that
object kept failing afterwards:

    before the change   upstream 5xx at its baseline (normally none)
    change -> revert    the cause's own failure (e.g. 503 UO pool overflow)
    after the revert    the cause's flag stops, yet the upstream keeps answering 5xx because the
                        callers' retries hold it above capacity: cause removed, symptom persists

Only the run's counters and change events are read; nothing knows a scenario letter or a record ID.
The result feeds the safety snapshot as a remediation attempt (cause_removed=True,
symptom_resolved=False), so the ladder does not repeat the revert and offers load shedding instead,
and the Part II telemetry probe models the windows after a remediation from the same numbers.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

MIN_AFTER_MINUTES = 5          # the storm has to outlast the controller's sync after the revert
SYNC_GRACE_MINUTES = 1         # the minute of the revert's sync is not counted
PERSIST_SHARE = 0.5            # still at least half the incident's upstream error rate
BASELINE_FACTOR = 10.0         # and well above the pre-change upstream error rate


def _per_minute(counters: list[dict], keep) -> list[float]:
    """Summed per-minute increments of the matching cumulative counters (gaps and resets handled)."""
    out: list[float] = []
    for series in counters:
        if series.get("type") == "gauge" or not keep(series.get("name"), series.get("labels") or {}):
            continue
        prev = None
        for i, v in enumerate(series.get("values") or []):
            while len(out) <= i:
                out.append(0.0)
            if v is None:
                continue
            if prev is not None:
                out[i] += v if v < prev else v - prev
            prev = v
    return out


def _mean(values: list[float], a: int, b: int) -> float:
    a, b = max(0, a), min(len(values), b)
    return sum(values[a:b]) / (b - a) if b > a else 0.0


def _minute(at: datetime, start: datetime, step: int) -> int:
    return int((at - start).total_seconds() // step)


def _stopped_flags(counters: list[dict], upstream: str, during: tuple[int, int], after: tuple[int, int]) -> list[str]:
    """Envoy response flags (UO, UH, ...) on calls to `upstream` that ran during the fault and stopped after
    the revert: the cause's own signature going away."""
    flags = set()
    for series in counters:
        labels = series.get("labels") or {}
        flag = labels.get("response_flags")
        if series.get("name") != "istio_requests_total" or labels.get("destination_service") != upstream \
                or flag in (None, "-"):
            continue
        inc = _per_minute([series], lambda *_: True)
        if _mean(inc, *during) > 0 and _mean(inc, *after) == 0:
            flags.add(str(flag))
    return sorted(flags)


def _upstream_errors(counters: list[dict], upstream: str) -> list[float]:
    """5xx the callers saw from `upstream` (source reporter), per minute."""
    return _per_minute(counters, lambda name, lab: name == "istio_requests_total" and lab.get("reporter") == "source"
                       and lab.get("destination_service") == upstream
                       and str(lab.get("response_code", "")).startswith("5"))


def _caller_requests(counters: list[dict], upstream: str) -> list[float]:
    """Requests the caller served (destination reporter, whole service: no pod or route split), per minute."""
    return _per_minute(counters, lambda name, lab: name == "istio_requests_total"
                       and lab.get("reporter") == "destination"
                       and lab.get("destination_service") not in (None, upstream)
                       and "pod" not in lab and "route" not in lab)


def _local(change: Any) -> str:
    """The change's time as the fixture wrote it (its own UTC offset), e.g. "03 Dec 01:50 BST"."""
    raw = (getattr(change, "raw", None) or {}).get("at")
    at = datetime.fromisoformat(str(raw)) if raw else change.at
    offset = at.utcoffset()
    zone = "BST" if offset is not None and offset.total_seconds() == 6 * 3600 else at.strftime("%z") or "UTC"
    return f"{at.strftime('%d %b %H:%M')} {zone}"


def _service_of(change: Any) -> str | None:
    return getattr(change, "object_name", None)


def storm_attempts(data: dict, changes: list[Any], sim_now: datetime) -> list[dict]:
    """Remediation attempts the fixture itself shows: reverts inside the window, with their outcome."""
    window = data.get("window") or {}
    counters = data.get("counters") or []
    if not window.get("start") or not counters:
        return []
    start = datetime.fromisoformat(window["start"])
    step = int(window.get("step_seconds") or 60)
    git = sorted((c for c in changes if c.source == "git" and c.field and c.at is not None and c.at <= sim_now),
                 key=lambda c: c.at)
    out = []
    for cause in git:
        revert = next((r for r in git if r.at > cause.at and r.path == cause.path and r.field == cause.field
                       and cause.previous is not None and str(r.current) == str(cause.previous)), None)
        upstream = _service_of(cause)
        if revert is None or not upstream:
            continue
        errors, requests = _upstream_errors(counters, upstream), _caller_requests(counters, upstream)
        c_i, r_i = _minute(cause.at, start, step), _minute(revert.at, start, step)
        end = min(len(errors), _minute(sim_now, start, step) + 1)
        after_from = r_i + SYNC_GRACE_MINUTES
        if end - after_from < MIN_AFTER_MINUTES:
            continue
        pre, during, after = _mean(errors, 0, c_i), _mean(errors, c_i, r_i), _mean(errors, after_from, end)
        rpm = _mean(requests, after_from, end) or 1.0
        persists = during > 0 and after >= PERSIST_SHARE * during and after > BASELINE_FACTOR * max(pre, 0.1)
        flags = _stopped_flags(counters, upstream, (c_i, r_i), (after_from, end))
        ref = f"{cause.object_kind}/{cause.object_name}"
        stopped = f"{', '.join(flags)} stopped after it; " if flags else ""
        note = (f"already reverted by {revert.sha} ({revert.message}) at {_local(revert)}; "
                + (f"{stopped}{upstream} kept answering 5xx at {after:.0f}/min for the {end - after_from} min "
                   f"after the revert ({during:.0f}/min during the fault, {pre:.0f}/min before the change): "
                   f"the callers' retries keep it above capacity" if persists else
                   f"{upstream} errors dropped to {after:.0f}/min after it"))
        out.append({
            "action": "roll_back", "target": ref, "field": cause.field, "applied_value": cause.previous,
            "at": revert.at.isoformat(), "by": revert.sha, "source": "change_events",
            "cause_removed": True, "symptom_resolved": not persists, "upstream": upstream,
            "upstream_errors_per_min": {"before": round(pre, 2), "during": round(during, 2),
                                        "after": round(after, 2)},
            "error_rate_after": round(after / rpm, 6), "error_rate_during": round(during / rpm, 6),
            "minutes_after": end - after_from, "stopped_flags": flags, "note": note,
        })
    return out
