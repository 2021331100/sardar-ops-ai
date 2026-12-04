"""Anti-corruption layer for the organizer fixtures (Appendix A, owner: Milon).

Turns the shipped compact files into named-field records with absolute UTC timestamps.
Nothing here knows scenario letters or record IDs: everything is read from the file,
so a judge-generated fixture set with another seed loads the same way.

Output records are plain dicts whose keys match the domain types in CONTRACTS.md §3
(``RequestObservation``, ``MetricSample``); the ingest step adds ``run_id``.
"""
from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sardar.domain.slo.counters import CounterSeries, Timeline, parse_counters

READINGS = ("corrected", "part1")
REQUIRED_COLUMNS = ("timestamp", "route", "service", "outcome", "attempt_number", "is_canary", "mesh_rejected")


class FixtureError(ValueError):
    """The fixture is missing or malformed; the message names the file and field."""


def to_utc(value: str | datetime) -> datetime:
    ts = datetime.fromisoformat(value) if isinstance(value, str) else value
    if ts.tzinfo is None:
        raise FixtureError(f"timestamp without UTC offset: {value!r}")
    return ts.astimezone(UTC)


@dataclass(frozen=True)
class ScenarioInfo:
    id: str
    title: str
    part: str                       # "I" (compact A-H) | "II" (advanced) | "variant"
    file: str
    requirements: tuple[str, ...] = ()
    counts: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class LoadedScenario:
    scenario: str
    title: str
    reading: str
    source: str
    window_start: datetime
    window_end: datetime
    requests_per_second: float
    context: dict[str, Any]
    requests: list[dict[str, Any]]
    metrics: list[dict[str, Any]]
    logs: list[dict[str, Any]]
    spans: list[dict[str, Any]]
    config_revisions: list[dict[str, Any]]
    notes: dict[str, Any]           # errata (part1) or corrections (corrected), kept verbatim


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FixtureError(f"fixture not found: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise FixtureError(f"{path.name}: invalid JSON ({exc})") from exc


def _requests(data: dict[str, Any], start: datetime, source: str) -> list[dict[str, Any]]:
    block = data.get("request_observations") or {}
    columns = block.get("columns") or []
    missing = [c for c in REQUIRED_COLUMNS if c not in columns]
    if missing:
        raise FixtureError(f"{source}: request_observations.columns lacks {missing}")
    out = []
    for n, row in enumerate(block.get("rows") or [], start=1):
        if len(row) != len(columns):
            raise FixtureError(f"{source}: request row {n} has {len(row)} values, expected {len(columns)}")
        rec = dict(zip(columns, row, strict=True))
        offset = rec.pop("timestamp")
        rec["id"] = f"REQ-{n:05d}"                       # Appendix A.2: derived, not stored
        rec["ts"] = start + timedelta(seconds=offset)
        rec["attempt_number"] = int(rec["attempt_number"])
        rec["is_canary"] = bool(rec["is_canary"])
        rec["mesh_rejected"] = bool(rec["mesh_rejected"])
        rec["latency_ms"] = int(rec.get("latency_ms") or 0)
        out.append(rec)
    return out


def _metrics(data: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for m in data.get("metric_series") or []:
        value = m.get("value")
        out.append({
            "id": m["id"],
            "name": m["name"],
            "labels": {str(k): str(v) for k, v in (m.get("labels") or {}).items()},
            "window_start": to_utc(m["window_start"]),
            "window_end": to_utc(m["window_end"]),
            "value": None if value is None else float(value),
        })
    return out


class FixtureLoader:
    """Reads one fixture root (the organizer layout, or a seed-regenerated copy of it)."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def _part1_path(self, scenario: str, reading: str) -> Path:
        if reading not in READINGS:
            raise FixtureError(f"unknown reading '{reading}' (use one of {READINGS})")
        folder = self.root / "corrected" if reading == "corrected" else self.root
        return folder / f"scenario-{scenario}.compact.json"

    def list_scenarios(self) -> list[ScenarioInfo]:
        out: list[ScenarioInfo] = []
        part1 = self.root / "index.json"
        if part1.exists():
            for s in _read_json(part1).get("scenarios", []):
                out.append(ScenarioInfo(s["id"], s["title"], "I", s["file"],
                                        tuple(s.get("requirements", [])), s.get("counts", {})))
        advanced = self.root / "advanced" / "index.json"
        if advanced.exists():
            idx = _read_json(advanced)
            for s in idx.get("scenarios", []):
                out.append(ScenarioInfo(s["id"], s["title"], "II", f"advanced/{s['file']}",
                                        tuple(s.get("requirements", [])), s.get("counts", {})))
            for v in idx.get("variants", []):
                req = v.get("requirement")
                out.append(ScenarioInfo(v["id"], v["title"], "variant", f"advanced/{v['file']}",
                                        (req,) if req else (), v.get("counts", {})))
        return out

    def load(self, scenario: str, reading: str = "corrected") -> LoadedScenario:
        path = self._part1_path(scenario, reading)
        data = _read_json(path)
        window = data.get("window") or {}
        try:
            start, end = to_utc(window["start"]), to_utc(window["end"])
        except KeyError as exc:
            raise FixtureError(f"{path.name}: window.{exc.args[0]} is missing") from exc
        if end <= start:
            raise FixtureError(f"{path.name}: window end is not after start")
        notes = {k: data[k] for k in ("errata", "corrections", "reading") if data.get(k) is not None}
        return LoadedScenario(
            scenario=str(data.get("scenario", scenario)),
            title=str(data.get("title", "")),
            reading=reading,
            source=str(path),
            window_start=start,
            window_end=end,
            requests_per_second=float(window.get("requests_per_second", 0)),
            context=data.get("context") or {},
            requests=_requests(data, start, path.name),
            metrics=_metrics(data),
            logs=list(data.get("log_lines") or []),
            spans=list(data.get("trace_spans") or []),
            config_revisions=list(data.get("config_revisions") or []),
            notes=notes,
        )

    def load_advanced(self, file: str) -> dict[str, Any]:
        """Part II scenario or variant, returned raw (72 h counters are parsed by the R8 evaluator)."""
        return _read_json(self.root / file)

    def load_counters(self, file: str) -> tuple[Timeline, list[CounterSeries], dict[str, Any]]:
        """72 h counters of a Part II file as a timeline, typed series and the file's context."""
        data = self.load_advanced(file)
        window = data.get("window") or {}
        try:
            timeline = Timeline(to_utc(window["start"]), int(window["step_seconds"]), int(window["points"]))
        except KeyError as exc:
            raise FixtureError(f"{file}: window.{exc.args[0]} is missing") from exc
        series = parse_counters(data.get("counters") or [])
        short = [s.name for s in series if len(s.values) != timeline.points]
        if short:
            raise FixtureError(f"{file}: {len(short)} series do not have {timeline.points} points")
        return timeline, series, data.get("context") or {}


def generate_fixtures(tool: str | Path, seed: int, out_dir: str | Path, timeout: int = 300) -> Path:
    """Regenerate the whole fixture set with another seed (judges may do the same)."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [sys.executable, "-I", str(tool), "--seed", str(int(seed)), "--out", str(out)],
        capture_output=True, text=True, timeout=timeout, cwd=out, check=False,
    )
    if result.returncode != 0:
        raise FixtureError(f"make_fixtures failed for seed {seed}: {result.stderr.strip()[-500:]}")
    return out
