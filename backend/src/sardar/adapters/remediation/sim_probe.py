"""TelemetryProbe over Milon's sim telemetry (adapters/metrics/sim_telemetry.py, CONTRACTS §11).

Builds the ClusterSnapshot Milon's generator reads from the simulated cluster, asks for the next
window and reports the user-visible error rate before and after. The objective comes from slo.yaml.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sardar.adapters.metrics.sim_telemetry import ClusterSnapshot, SimTelemetry, parse_sim_settings
from sardar.adapters.remediation.fixture_feed import FixtureSets, advanced_file, from_change_event
from sardar.adapters.remediation.storm import storm_attempts
from sardar.domain.remediation.ports import RunInfo


class SimTelemetryProbe:
    """Reads the fixture set the run was replayed from (its seed's set, else the shipped one)."""

    def __init__(self, fixtures: str | Path | FixtureSets, slo_raw: dict | None = None) -> None:
        self.sets = fixtures if isinstance(fixtures, FixtureSets) else FixtureSets(fixtures)
        self.slo = slo_raw or {}
        self._telemetry: dict[Path, SimTelemetry] = {}

    def telemetry(self, run: RunInfo) -> SimTelemetry:
        root = self.sets.root(run)
        if root not in self._telemetry:
            self._telemetry[root] = SimTelemetry(self.sets.loader(run).load,
                                                 parse_sim_settings(self.slo.get("simulation")))
        return self._telemetry[root]

    def objective(self, service: str) -> float:
        services = self.slo.get("services") or {}
        cfg = services.get(service) or (next(iter(services.values())) if len(services) == 1 else {})
        return float(cfg.get("objective", 0.999))

    def window(self, run: RunInfo, cluster: Any, index: int, applied_at: datetime | None,
               out_of_band: bool, load_shed: bool, fields: list[tuple[str, str, str]] | None = None) -> dict:
        if advanced_file(self.sets.loader(run), run.scenario):
            return self._counter_window(run, cluster, index, out_of_band, fields or [], load_shed)
        length = run.window_end - run.window_start
        values = cluster.values()
        controller = next((s for s in (cluster.controller_state(ref) for ref in {r for r, _ in values}) if s), None)
        state = ClusterSnapshot(values=values, now=run.window_end + length * (index - 1), applied_at=applied_at,
                                applied_out_of_band=out_of_band, controller=controller, load_shed=load_shed,
                                window_index=index)
        telemetry = self.telemetry(run)
        rows = telemetry.next_window(run, state)
        w = telemetry.last
        return {"index": index, "mode": w.mode, "reason": w.reason, "start": w.start, "end": w.end,
                "seconds": int((w.end - w.start).total_seconds()), "error_rate_before": w.error_rate_before,
                "error_rate_after": w.error_rate_after, "revert_at": w.revert_at, "observations": len(rows)}

    # ------------------------------------------------------------------ Part II runs (counters)
    def _storm(self, run: RunInfo, data: dict, fields: list[tuple[str, str, str]]) -> dict | None:
        """The run's counters show this same revert already ran and the upstream kept failing after it."""
        changes = [from_change_event(run.id, i, e) for i, e in enumerate(data.get("change_events") or [], start=1)]
        return next((a for a in storm_attempts(data, changes, run.sim_now)
                     if a["symptom_resolved"] is False and _matches(a, fields)), None)


    def _counter_window(self, run: RunInfo, cluster: Any, index: int, out_of_band: bool,
                        fields: list[tuple[str, str, str]], load_shed: bool = False) -> dict:
        """Stand-in until sim telemetry covers Part II runs: the run's own counters give the error rate
        before the change (baseline) and during the incident; the window shows the baseline only when
        every reverted field holds its restored value and no reconciler fights an out-of-band write."""
        loader = self.sets.loader(run)
        data = loader.load_advanced(advanced_file(loader, run.scenario))
        total, bad = _destination_minutes(data.get("counters") or [])
        n = len(total)
        cut = max(1, int(n * 0.6))
        base = sum(bad[:cut]) / max(1, sum(total[:cut]))
        tail = max(1, min(30, n // 10))
        incident = sum(bad[-tail:]) / max(1, sum(total[-tail:]))
        restored = bool(fields) and all(str(cluster.current(ref, f)) == str(v) for ref, f, v in fields)
        fighting = out_of_band and any((cluster.controller_state(ref) or {}).get("mode") == "self_heal"
                                       and not (cluster.controller_state(ref) or {}).get("sync_window_active")
                                       for ref, _, _ in fields)
        healthy = restored and not fighting
        start = run.window_end + timedelta(minutes=5 * (index - 1))
        storm = self._storm(run, data, fields) if healthy else None
        if storm is not None:
            if load_shed:
                reason = (f"load shedding is on: retries into {storm['upstream']} stop and excess calls are rejected "
                          "(mesh_rejected, outside the SLI), so its queue drains; error rate back to the pre-change "
                          "baseline (Part II run: modelled from the run's own counters)")
                return {"index": index, "mode": "recovered", "reason": reason, "start": start,
                        "end": start + timedelta(minutes=5), "seconds": 300,
                        "error_rate_before": storm["error_rate_after"], "error_rate_after": base,
                        "revert_at": None, "observations": 0}
            reason = (f"cause removed, symptom persists: {storm['note']}; no load-shedding step is active "
                      "(modelled from the run's own counters)")
            return {"index": index, "mode": "storm", "reason": reason, "start": start,
                    "end": start + timedelta(minutes=5), "seconds": 300,
                    "error_rate_before": storm["error_rate_during"], "error_rate_after": storm["error_rate_after"],
                    "revert_at": None, "observations": 0}
        reason = ("reverted fields hold their restored values; error rate back to the pre-change baseline "
                  "(Part II run: modelled from the run's own counters)" if healthy else
                  "the cause is still live" + (" (a reconciler reverts the out-of-band write)" if fighting else "")
                  + "; error rate stays at the incident level (modelled from the run's own counters)")
        return {"index": index, "mode": "recovered" if healthy else "unchanged", "reason": reason, "start": start,
                "end": start + timedelta(minutes=5), "seconds": 300, "error_rate_before": incident,
                "error_rate_after": base if healthy else incident, "revert_at": None, "observations": 0}


def _matches(attempt: dict, fields: list[tuple[str, str, str]]) -> bool:
    return any(attempt.get("target") == ref and attempt.get("field") == f and str(attempt.get("applied_value")) == str(v)
               for ref, f, v in fields)


def _destination_minutes(counters: list[dict]) -> tuple[list[int], list[int]]:
    """Per-minute request and 5xx increments for payments-api, destination reporter (gaps and resets handled)."""
    total: list[int] = []
    bad: list[int] = []
    for series in counters:
        labels = series.get("labels") or {}
        if series.get("name") != "istio_requests_total" or labels.get("reporter") != "destination" \
                or labels.get("destination_service") != "payments-api":
            continue
        is_bad = str(labels.get("response_code", "")).startswith("5")
        values = series.get("values") or []
        prev = None
        for i, v in enumerate(values):
            while len(total) <= i:
                total.append(0)
                bad.append(0)
            if v is None:
                continue
            inc = v if prev is None or v < prev else v - prev
            if prev is not None:
                total[i] += inc
                if is_bad:
                    bad[i] += inc
            prev = v
    return total, bad

