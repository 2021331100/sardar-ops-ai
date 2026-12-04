"""Scenario replay: fixture -> store -> run_pipeline job (owner: Milon).

Every replay is a new run (RUN-xxxx); earlier runs are kept (R6). Loading does not detect:
the replay only ingests and enqueues ``run_pipeline``; an incident opens later, and only
if the Observe stage finds an anomaly.

Requests, metric samples and 72 h counters go to Milon's tables. Logs, spans and change
events are handed to Omi's ingest functions when they exist (``sardar.adapters.logs.ingest
.store_logs`` and friends); until then the hand-off is recorded as pending.
"""
from __future__ import annotations

import importlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sardar.adapters.ingest.fixture_loader import (
    FixtureError,
    FixtureLoader,
    ScenarioInfo,
    generate_fixtures,
    to_utc,
)
from sardar.adapters.ingest.observe_store import ObserveStore
from sardar.app.config import load_yaml, settings
from sardar.domain.errors import NotFound, ValidationFailed
from sardar.domain.events import DomainEvent, EventType
from sardar.domain.slo.config import SloConfigError
from sardar.domain.slo.counters import Timeline, parse_counters
from sardar.domain.slo.stage import CollectStage, ObserveConfig, ObserveStage, parse_observe_config
from sardar.domain.types import ScenarioRun

# (module, function, record key in the fixture) for Omi's ingest functions
HANDOFFS = {
    "logs": ("sardar.adapters.logs.ingest", "store_logs"),
    "spans": ("sardar.adapters.traces.ingest", "store_spans"),
    "changes": ("sardar.adapters.changes.ingest", "store_changes"),
}


def fixtures_root(seed: int | None = None) -> Path:
    s = settings()
    base = s.fixtures_dir if (s.fixtures_dir / "index.json").exists() else s.repo_root / "pset_final" / "fixtures"
    if seed is None:
        return base
    out = s.repo_root / "data" / f"fixtures-{int(seed)}"
    if not (out / "index.json").exists():
        tool = s.repo_root / "pset_final" / "tools" / "make_fixtures.py"
        if not tool.exists():
            raise ValidationFailed("Cannot generate fixtures for a seed",
                                   detail="pset_final/tools/make_fixtures.py is missing")
        generate_fixtures(tool, int(seed), out)
    return out


def active_slo_config(observe: ObserveStore) -> tuple[str, dict[str, Any]]:
    """The newest saved version, else config/slo.yaml as version 'file'."""
    latest = observe.latest_config()
    return latest if latest is not None else ("file", load_yaml("slo"))


def observe_config(observe: ObserveStore) -> ObserveConfig:
    version, raw = active_slo_config(observe)
    try:
        return parse_observe_config(raw, version)
    except SloConfigError as exc:
        raise ValidationFailed("SLO configuration is invalid", detail=str(exc)) from exc


def build_observe_stages(observe: ObserveStore, incidents=None) -> list:
    """Collect + Observe for the pipeline (Sagor's deps registers these)."""
    return [CollectStage(observe), ObserveStage(observe, lambda: observe_config(observe), incidents)]


def _handoff(run: ScenarioRun, kind: str, records: list[dict[str, Any]]) -> str:
    if not records:
        return "none"
    module_name, func_name = HANDOFFS[kind]
    try:
        func = getattr(importlib.import_module(module_name), func_name)
    except (ImportError, AttributeError):
        return "pending: ingest function not available"
    func(run, records)
    return "stored"


class ReplayService:
    def __init__(self, observe: ObserveStore, store) -> None:
        self.observe = observe
        self.store = store              # Sagor's SqliteStore: next_id + append (events + outbox)

    def scenarios(self, seed: int | None = None) -> list[ScenarioInfo]:
        return FixtureLoader(fixtures_root(seed)).list_scenarios()

    def _info(self, loader: FixtureLoader, scenario_id: str) -> ScenarioInfo:
        for info in loader.list_scenarios():
            if info.id == scenario_id:
                return info
        raise NotFound(f"Scenario {scenario_id} not found",
                       detail="see GET /api/scenarios for the scenarios in the fixture index")

    def replay(self, scenario_id: str, *, seed: int | None, reading: str, actor: str, role: str) -> dict[str, Any]:
        if reading not in ("corrected", "part1"):
            raise ValidationFailed(f"Unknown reading {reading!r}", detail="reading must be corrected or part1")
        loader = FixtureLoader(fixtures_root(seed))
        info = self._info(loader, scenario_id)
        run_id = self.store.next_id("run")
        try:
            if info.part == "I":
                doc = self._replay_part1(loader, info, run_id, seed, reading, actor)
            else:
                doc = self._replay_advanced(loader, info, run_id, seed, reading, actor)
        except FixtureError as exc:
            raise ValidationFailed(f"Fixture for {scenario_id} could not be loaded", detail=str(exc)) from exc
        event = DomainEvent(
            id=self.store.next_id("event"), seq=None, entity_id=run_id, entity_type="platform",
            type=EventType.SCENARIO_REPLAYED, actor=actor, role=role, ts=datetime.now(UTC),
            payload={"run_id": run_id, "scenario": scenario_id, "seed": seed, "reading": reading,
                     "counts": doc["counts"]},
            correlation_id=run_id,
        )
        self.store.append([event], outbox=[{"topic": "run_pipeline", "payload": {"run_id": run_id}}])
        out = self.observe.get_run(run_id)
        assert out is not None
        return out

    def _replay_part1(self, loader, info, run_id, seed, reading, actor) -> dict[str, Any]:
        sc = loader.load(info.id, reading)
        run = ScenarioRun(run_id, info.id, seed, reading, sc.window_start, sc.window_end, sc.window_end)
        counts = {"requests": len(sc.requests), "metrics": len(sc.metrics),
                  "handoff": {"logs": _handoff(run, "logs", sc.logs), "spans": _handoff(run, "spans", sc.spans),
                              "changes": _handoff(run, "changes", sc.config_revisions)}}
        self.observe.create_run(run, title=sc.title or info.title, part=info.part, source_file=info.file,
                                requests_per_second=sc.requests_per_second, context=sc.context, counts=counts,
                                actor=actor, requests=sc.requests, samples=sc.metrics)
        return {"counts": counts, "created_at_dt": sc.window_end}

    def _replay_advanced(self, loader, info, run_id, seed, reading, actor) -> dict[str, Any]:
        data = loader.load_advanced(info.file)
        window = data.get("window") or {}
        try:
            timeline = Timeline(to_utc(window["start"]), int(window["step_seconds"]), int(window["points"]))
        except KeyError as exc:
            raise FixtureError(f"{info.file}: window.{exc.args[0]} is missing") from exc
        series = parse_counters(data.get("counters") or [])
        end = timeline.start + timedelta(seconds=timeline.step_seconds * timeline.points)
        run = ScenarioRun(run_id, info.id, seed, reading, timeline.start, end, end)
        changes = list(data.get("change_events") or [])
        otlp = data.get("otlp") or {}
        logs = list(otlp.get("logs") or data.get("log_lines") or [])
        spans = list(otlp.get("spans") or otlp.get("traces") or data.get("trace_spans") or [])
        counts = {"counter_series": len(series), "points": timeline.points,
                  "handoff": {"logs": _handoff(run, "logs", logs), "spans": _handoff(run, "spans", spans),
                              "changes": _handoff(run, "changes", changes)}}
        self.observe.create_run(run, title=info.title, part=info.part, source_file=info.file,
                                requests_per_second=0.0, context=data.get("context") or {}, counts=counts,
                                actor=actor, counters=(timeline, series))
        return {"counts": counts, "created_at_dt": end}
