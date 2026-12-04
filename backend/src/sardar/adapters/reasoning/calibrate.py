"""Run the attribution over labelled fixtures and store the measurement (R14, owner: Omi).

Usage: python -m sardar.adapters.reasoning.calibrate [--seed N] [--fixtures DIR]

Labels come from ``config/agent.yaml -> calibration.cases``; the exact answer for a case
is read from the organizer's acceptance file when the label names one. Nothing here
knows a scenario letter: a judge-regenerated fixture set is measured the same way.
"""

from __future__ import annotations

import argparse
import json
from datetime import timedelta
from pathlib import Path
from typing import Any

from sardar.adapters.changes.fixture import FixtureChangeSource
from sardar.adapters.logs.fixture import FixtureLogQuery
from sardar.adapters.reasoning.fixture_signals import FixtureSignals
from sardar.adapters.reasoning.wiring import indicators
from sardar.adapters.traces.fixture import FixtureTraceQuery
from sardar.adapters.traces.otlp import parse_ts
from sardar.app.config import load_yaml
from sardar.domain.attribution.stage import AttributeStage
from sardar.domain.learn.calibration import Calibration, CaseResult
from sardar.domain.slo.counters import Timeline, parse_counters
from sardar.domain.slo.stage import ObserveStage, parse_observe_config
from sardar.domain.types import PipelineContext, ScenarioRun

RUN = "RUN-CAL"


def _window(data: dict):
    w = data.get("window") or {}
    start = parse_ts(w.get("start"))
    end = parse_ts(w.get("end")) or start + timedelta(seconds=int(w["step_seconds"]) * int(w["points"]))
    return start, end


def _answer(case: dict, repo_root: Path) -> tuple[str, str] | None:
    ref = case.get("answer_from")  # "<acceptance file>#<case id>"
    if not ref:
        return None
    file, _, cid = ref.partition("#")
    data = json.loads((repo_root / file).read_text(encoding="utf-8"))
    entry = next((c for c in data.get("cases", []) if c.get("id") == cid), None)
    att = (entry or {}).get("attribution") or {}
    return (att["object"], att["field"]) if att.get("object") and att.get("field") else None


class _FixtureObserveSource:
    """Observe's source over one fixture's own counters, so calibration sees the anomaly production sees."""

    def __init__(self, data: dict) -> None:
        self.data = data

    def run_facts(self, run_id: str) -> dict:
        return {"context": self.data.get("context") or {}, "requests_per_second": 0}

    def requests(self, run_id: str, start, end, service=None) -> list:
        return []

    def all_samples(self, run_id: str) -> list:
        return []

    def counters(self, run_id: str):
        w = self.data.get("window") or {}
        if not self.data.get("counters") or not w.get("step_seconds"):
            return None
        timeline = Timeline(parse_ts(w["start"]), int(w["step_seconds"]), int(w["points"]))
        return timeline, parse_counters(self.data["counters"])


def observed_anomaly(data: dict, ctx: PipelineContext) -> Any:
    """Run Milon's Observe stage on the fixture: the incident's kind (latency, a merchant...) decides
    which comparison attribution makes, exactly as in a replay. None when nothing fires."""
    try:
        cfg = parse_observe_config(load_yaml("slo"), "file")
        ObserveStage(_FixtureObserveSource(data), lambda: cfg).run(ctx)
    except (KeyError, ValueError, TypeError):
        return None
    return ctx.anomaly


def run_case(
    path: Path, expect: str, answer: tuple[str, str] | None, config: dict, name: str = ""
) -> CaseResult:
    data = json.loads(path.read_text(encoding="utf-8"))
    logs, traces, changes = FixtureLogQuery(), FixtureTraceQuery(), FixtureChangeSource()
    log_rows, span_rows, change_rows = logs.load(RUN, data), traces.load(RUN, data), changes.load(RUN, data)
    metrics = FixtureSignals(data, RUN)
    start, end = _window(data)
    ctx = PipelineContext(
        run=ScenarioRun(RUN, path.stem, None, "corrected", start, end, end), incident=None, anomaly=None
    )
    ctx.anomaly = observed_anomaly(data, ctx)
    AttributeStage(logs, traces, changes, metrics=metrics,
                   config={**config, "indicators": config.get("indicators") or indicators()}).run(ctx)
    att = ctx.attribution
    cited = tuple(e.id for c in att.candidates for e in c.evidence) + tuple(
        e.id for r in att.ruled_out for e in r.evidence
    )
    resolvable = frozenset(
        {x.id for x in log_rows} | {x.id for x in span_rows} | {x.id for x in change_rows} | metrics.ids()
    )
    named = (att.cause.object_ref, att.cause.field) if att.cause else None
    return CaseResult(
        name or path.name,
        expect,
        att.verdict,
        named,
        answer,
        cited,
        resolvable,
        note="; ".join(att.missing_evidence[:2]),
    )


def calibrate(fixtures: Path, cases: list[dict], repo_root: Path, config: dict | None = None) -> dict:
    cal = Calibration()
    skipped = []
    for case in cases:
        path = fixtures / case["file"]
        if not path.exists():
            skipped.append(case["file"])
            continue
        cal.cases.append(run_case(path, case["expect"], _answer(case, repo_root), config or {}, case["file"]))
    return {**cal.summary(), "skipped": skipped}


def main(argv: list[str] | None = None) -> None:
    from sardar.adapters.reasoning.learning_store import LearningStore
    from sardar.adapters.remediation.factory import fixtures_root
    from sardar.adapters.store.migrate import migrate
    from sardar.app.config import REPO_ROOT, load_yaml, settings
    from sardar.app.deps import clock

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=None, help="seed the fixture set was generated with")
    parser.add_argument("--fixtures", type=Path, default=None)
    args = parser.parse_args(argv)
    s = settings()
    migrate(s.db_path)  # idempotent; a fresh checkout has no tables yet
    root = args.fixtures or fixtures_root(s.fixtures_dir, s.repo_root)
    cfg: dict[str, Any] = load_yaml("agent")
    results = calibrate(
        root, cfg.get("calibration", {}).get("cases", []), REPO_ROOT, cfg.get("attribution", {})
    )
    label = f"measured, seed {args.seed}" if args.seed is not None else "measured, organizer fixtures"
    rid = LearningStore(s.db_path).add_calibration(
        seed=args.seed, label=label, results=results, at=clock().now()
    )
    print(
        json.dumps(
            {"id": rid, "label": label, **{k: v for k, v in results.items() if k != "cases"}}, indent=1
        )
    )


if __name__ == "__main__":
    main()
