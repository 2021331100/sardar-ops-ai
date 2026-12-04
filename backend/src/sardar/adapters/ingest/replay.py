"""Scenario replay: fixture -> store -> run_pipeline job (owner: Milon).

Every replay is a new run (RUN-xxxx); earlier runs are kept (R6). Loading does not detect:
the replay only ingests and enqueues ``run_pipeline``; an incident opens later, and only
if the Observe stage finds an anomaly.

Requests, metric samples and 72 h counters go to Milon's tables. Logs, spans and change
events are handed to Omi's ingest functions (``sardar.adapters.logs.ingest.store_logs``,
``traces.ingest.store_spans``, ``changes.ingest.store_changes``). The run row, its
``scenario_replayed`` event and the ``run_pipeline`` job are written in one transaction.
"""
from __future__ import annotations

import importlib
import os
import shutil
import subprocess
import uuid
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


COMPLETE_MARKER = ".complete"      # written last: a set without it is half-written and is regenerated


def seed_dir(seed: int) -> Path:
    return settings().repo_root / "data" / f"fixtures-{int(seed)}"


def seed_ready(seed: int) -> bool:
    return (seed_dir(seed) / COMPLETE_MARKER).exists()


def _generate_seed(seed: int, out: Path) -> None:
    """Generate into a private temp directory and move it into place only after success.

    make_fixtures.py writes index.json before advanced/ and corrected/, so a timeout or a crash
    midway must never leave ``out`` looking complete. Two concurrent generations of one seed each
    use their own temp directory; the first to finish wins and the other is discarded.
    """
    tool = settings().repo_root / "pset_final" / "tools" / "make_fixtures.py"
    if not tool.exists():
        raise ValidationFailed("Cannot generate fixtures for a seed", detail="pset_final/tools/make_fixtures.py is missing")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.parent / f".{out.name}.tmp-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    try:
        try:
            generate_fixtures(tool, int(seed), tmp)
        except subprocess.TimeoutExpired as exc:
            raise ValidationFailed(f"Fixture generation for seed {seed} timed out",
                                   detail=f"make_fixtures.py ran longer than {exc.timeout:g} s; try again") from exc
        except FixtureError as exc:
            raise ValidationFailed(f"Fixture generation for seed {seed} failed", detail=str(exc)) from exc
        if not (tmp / "index.json").exists():
            raise ValidationFailed(f"Fixture generation for seed {seed} failed",
                                   detail="make_fixtures.py finished without writing index.json")
        (tmp / COMPLETE_MARKER).write_text(datetime.now(UTC).isoformat(), encoding="utf-8")
        if (out / COMPLETE_MARKER).exists():
            return                                       # another request finished first
        if out.exists():
            shutil.rmtree(out)                           # a half-written set from an older version
        try:
            tmp.rename(out)
        except OSError:
            if not (out / COMPLETE_MARKER).exists():     # lost a race to a complete set: fine
                raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def fixtures_root(seed: int | None = None, *, generate: bool = True) -> Path:
    """The fixture set for ``seed`` (None: the shipped set).

    With ``generate=False`` a seed whose set is not complete yet raises NotFound instead of
    running the generator, so a read (GET /scenarios) never starts a minutes-long job.
    """
    s = settings()
    base = s.fixtures_dir if (s.fixtures_dir / "index.json").exists() else s.repo_root / "pset_final" / "fixtures"
    if seed is None:
        return base
    out = seed_dir(seed)
    if not seed_ready(seed):
        if not generate:
            raise NotFound(f"Fixtures for seed {seed} are not generated yet",
                           detail="the first replay with this seed generates them")
        _generate_seed(int(seed), out)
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


def build_observe_stages(observe: ObserveStore) -> list:
    """Collect + Observe, for tests and tools; the worker builds them through from_services."""
    return [CollectStage(observe), ObserveStage(observe, lambda: observe_config(observe))]


def _handoff(run: ScenarioRun, kind: str, records: list[dict[str, Any]] | dict[str, Any],
             context: dict[str, Any] | None = None) -> str:
    if not records:
        return "none"
    module_name, func_name = HANDOFFS[kind]
    try:
        func = getattr(importlib.import_module(module_name), func_name)
    except (ImportError, AttributeError):
        return "pending: ingest function not available"
    if kind == "changes":
        # the fixture context carries the remediation attempt (H): without it attribution declines
        func(run, records, context=dict(context or {}))
    else:
        func(run, records)
    return "stored"


class ReplayService:
    def __init__(self, observe: ObserveStore, store) -> None:
        self.observe = observe
        self.store = store              # Sagor's SqliteStore: next_id + append (events + outbox)

    def scenarios(self, seed: int | None = None) -> tuple[list[ScenarioInfo], bool]:
        """The scenario index for ``seed``, and whether that seed's set is generated.

        Never generates: until the first replay with this seed, the shipped index is listed
        (same scenario ids) and the flag is False.
        """
        ready = seed is None or seed_ready(seed)
        root = fixtures_root(seed, generate=False) if ready else fixtures_root(None)
        try:
            return FixtureLoader(root).list_scenarios(), ready
        except FixtureError as exc:
            raise ValidationFailed("Fixture index could not be read", detail=str(exc)) from exc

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
                run, ingest = self._replay_part1(loader, info, run_id, seed, reading)
            else:
                run, ingest = self._replay_advanced(loader, info, run_id, seed, reading)
        except FixtureError as exc:
            raise ValidationFailed(f"Fixture for {scenario_id} could not be loaded", detail=str(exc)) from exc
        event = DomainEvent(
            id=self.store.next_id("event"), seq=None, entity_id=run_id, entity_type="platform",
            type=EventType.SCENARIO_REPLAYED, actor=actor, role=role, ts=datetime.now(UTC),
            payload={"run_id": run_id, "scenario": scenario_id, "seed": seed, "reading": reading,
                     "counts": ingest["counts"]},
            correlation_id=run_id,
        )
        # the run, its telemetry, the event and the run_pipeline job commit in one transaction
        self.observe.create_run(run, actor=actor, event=event,
                                jobs=[{"topic": "run_pipeline", "payload": {"run_id": run_id}}], **ingest)
        out = self.observe.get_run(run_id)
        assert out is not None
        return out

    def _replay_part1(self, loader, info, run_id, seed, reading) -> tuple[ScenarioRun, dict[str, Any]]:
        sc = loader.load(info.id, reading)
        run = ScenarioRun(run_id, info.id, seed, reading, sc.window_start, sc.window_end, sc.window_end)
        counts = {"requests": len(sc.requests), "metrics": len(sc.metrics),
                  "handoff": {"logs": _handoff(run, "logs", sc.logs), "spans": _handoff(run, "spans", sc.spans),
                              "changes": _handoff(run, "changes", sc.config_revisions, sc.context)}}
        return run, {"title": sc.title or info.title, "part": info.part, "source_file": info.file,
                     "requests_per_second": sc.requests_per_second, "context": sc.context, "counts": counts,
                     "requests": sc.requests, "samples": sc.metrics}

    def _replay_advanced(self, loader, info, run_id, seed, reading) -> tuple[ScenarioRun, dict[str, Any]]:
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
        # OTLP payloads stay whole ({"resourceLogs": [...]}, {"resourceSpans": [...]}): list() on the
        # dict would keep only its key names. Omi's store_logs / store_spans take a dict or a list.
        logs = otlp.get("logs") or data.get("log_lines") or []
        spans = otlp.get("spans") or otlp.get("traces") or data.get("trace_spans") or []
        counts = {"counter_series": len(series), "points": timeline.points,
                  "handoff": {"logs": _handoff(run, "logs", logs), "spans": _handoff(run, "spans", spans),
                              "changes": _handoff(run, "changes", changes, data.get("context"))}}
        return run, {"title": info.title, "part": info.part, "source_file": info.file,
                     "requests_per_second": 0.0, "context": data.get("context") or {}, "counts": counts,
                     "counters": (timeline, series)}
