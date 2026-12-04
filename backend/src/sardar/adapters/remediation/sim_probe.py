"""TelemetryProbe over Milon's sim telemetry (adapters/metrics/sim_telemetry.py, CONTRACTS §11).

Builds the ClusterSnapshot Milon's generator reads from the simulated cluster, asks for the next
window and reports the user-visible error rate before and after. The objective comes from slo.yaml.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from sardar.adapters.ingest.fixture_loader import FixtureLoader
from sardar.adapters.metrics.sim_telemetry import ClusterSnapshot, SimTelemetry, parse_sim_settings
from sardar.domain.remediation.ports import RunInfo


class SimTelemetryProbe:
    def __init__(self, fixtures_root: str | Path, slo_raw: dict | None = None) -> None:
        self.loader = FixtureLoader(fixtures_root)
        self.slo = slo_raw or {}
        self.telemetry = SimTelemetry(self.loader.load, parse_sim_settings(self.slo.get("simulation")))

    def objective(self, service: str) -> float:
        services = self.slo.get("services") or {}
        cfg = services.get(service) or (next(iter(services.values())) if len(services) == 1 else {})
        return float(cfg.get("objective", 0.999))

    def window(self, run: RunInfo, cluster: Any, index: int, applied_at: datetime | None,
               out_of_band: bool, load_shed: bool) -> dict:
        length = run.window_end - run.window_start
        values = cluster.values()
        controller = next((s for s in (cluster.controller_state(ref) for ref in {r for r, _ in values}) if s), None)
        state = ClusterSnapshot(values=values, now=run.window_end + length * (index - 1), applied_at=applied_at,
                                applied_out_of_band=out_of_band, controller=controller, load_shed=load_shed,
                                window_index=index)
        rows = self.telemetry.next_window(run, state)
        w = self.telemetry.last
        return {"index": index, "mode": w.mode, "reason": w.reason, "start": w.start, "end": w.end,
                "seconds": int((w.end - w.start).total_seconds()), "error_rate_before": w.error_rate_before,
                "error_rate_after": w.error_rate_after, "revert_at": w.revert_at, "observations": len(rows)}
