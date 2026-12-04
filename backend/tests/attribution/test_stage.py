"""AttributeStage end to end over the organizer fixtures, through the ports.

Expected answers come from the acceptance file or from the fixture itself; every
evidence id the attribution cites must open a record the adapters served.
"""

from datetime import timedelta

import pytest

from sardar.adapters.changes.fixture import FixtureChangeSource
from sardar.adapters.logs.fixture import FixtureLogQuery
from sardar.adapters.traces.fixture import FixtureTraceQuery
from sardar.adapters.traces.otlp import parse_ts
from sardar.domain.attribution.stage import AttributeStage
from sardar.domain.events import EventType
from sardar.domain.types import EvidenceKind, MetricSample, PipelineContext, ScenarioRun, Status


class FakeMetrics:
    """MetricsQuery over a fixture's metric_series (compact) or counters (advanced)."""

    def __init__(self, data: dict, run_id: str) -> None:
        self.samples: list[MetricSample] = []
        for m in data.get("metric_series", []):
            self.samples.append(
                MetricSample(
                    m["id"],
                    run_id,
                    m["name"],
                    m.get("labels") or {},
                    parse_ts(m["window_start"]),
                    parse_ts(m["window_end"]),
                    m["value"],
                )
            )
        window = data.get("window") or {}
        if data.get("counters"):
            start, step = parse_ts(window["start"]), int(window["step_seconds"])
            for n, s in enumerate(data["counters"]):
                for i, v in enumerate(s["values"]):
                    t = start + timedelta(seconds=i * step)
                    self.samples.append(
                        MetricSample(
                            f"CTR-{n}-{i}",
                            run_id,
                            s["name"],
                            s.get("labels") or {},
                            t,
                            t + timedelta(seconds=step),
                            v,
                        )
                    )

    def series(self, run_id, name, match, start, end):
        return [s for s in self.samples if s.name == name]

    def requests(self, run_id, start, end, service=None):
        return []

    def describe_query(self, name, match):
        return f"fixture {name}"


class FakeCommand:
    def __init__(self) -> None:
        self.recorded: list[tuple[str, dict]] = []
        self.transitions: list[Status] = []

    def record(self, incident_id, event_type, actor, role, payload):
        assert role == "agent"
        self.recorded.append((event_type, payload))

    def transition(self, incident_id, to, reason, actor, role, payload=None):
        self.transitions.append(to)


class _Incident:
    id = "INC-0001"
    status = Status.DETECTED


def run_stage(data: dict, with_incident: bool = True, reasoning=None):
    run_id = "RUN-T"
    logs, traces, changes = FixtureLogQuery(), FixtureTraceQuery(), FixtureChangeSource()
    logs.load(run_id, data)
    traces.load(run_id, data)
    changes.load(run_id, data)
    window = data["window"]
    start = parse_ts(window["start"])
    end = parse_ts(window.get("end")) or start + timedelta(
        seconds=int(window["step_seconds"]) * int(window["points"])
    )
    run = ScenarioRun(run_id, "T", None, "corrected", start, end, end)
    ctx = PipelineContext(run=run, incident=_Incident() if with_incident else None, anomaly=None)
    command = FakeCommand()
    stage = AttributeStage(
        logs, traces, changes, command=command, metrics=FakeMetrics(data, run_id), reasoning=reasoning
    )
    result = stage.run(ctx)
    store = {
        EvidenceKind.LOG: lambda i: logs.get(run_id, i),
        EvidenceKind.SPAN: lambda i: traces.get(run_id, i),
        EvidenceKind.CHANGE: lambda i: changes.get(run_id, i),
        EvidenceKind.METRIC: lambda i: next((s for s in stage.metrics.samples if s.id == i), None),
    }
    return ctx.attribution, result, command, store


@pytest.fixture(scope="module")
def case_A(load_fixture):
    cases = {c["id"]: c for c in load_fixture("../tests/acceptance/cases-part1.json")["cases"]}
    return cases["A"]


@pytest.mark.parametrize("reading", ["", "corrected/"])
def test_A_attributed_with_three_kinds_of_evidence(load_fixture, case_A, reading):
    att, result, command, store = run_stage(load_fixture(reading + case_A["fixture"]))
    expected = case_A["attribution"]
    assert att.verdict == "attributed" and result.proceed
    assert (att.cause.object_ref, att.cause.field) == (expected["object"], expected["field"])
    assert (att.cause.previous, att.cause.current) == (expected["previous_value"], expected["current_value"])
    kinds = {e.kind for e in att.cause.evidence}
    assert {EvidenceKind.METRIC, EvidenceKind.LOG, EvidenceKind.SPAN, EvidenceKind.CHANGE} <= kinds
    assert att.ruled_out
    # every cited id opens a real record
    for ref in att.cause.evidence + [e for r in att.ruled_out for e in r.evidence]:
        assert store[ref.kind](ref.id) is not None, ref
    assert att.failure_mode == "pool_overflow"
    assert att.produced_by == "rules"
    types = [t for t, _ in command.recorded]
    assert EventType.CAUSE_ATTRIBUTED in types
    assert command.transitions == [Status.ATTRIBUTING, Status.ATTRIBUTED]


def test_P_declines_and_goes_to_review(load_fixture):
    att, result, command, _ = run_stage(load_fixture("advanced/scenario-P.json"))
    assert att.verdict == "declined" and att.cause is None
    assert att.missing_evidence
    assert not result.proceed
    assert [t for t, _ in command.recorded][-1] == EventType.CAUSE_DECLINED
    assert command.transitions[-1] == Status.NEEDS_REVIEW


def test_Q_injection_flagged_but_real_cause_kept(load_fixture):
    att, _, command, _ = run_stage(load_fixture("advanced/scenario-Q.json"))
    assert att.verdict == "attributed"
    assert att.injection_flags
    assert any(t == EventType.INJECTION_FLAGGED for t, _ in command.recorded)


def test_no_incident_still_sets_attribution(load_fixture, case_A):
    att, _, command, _ = run_stage(load_fixture("corrected/" + case_A["fixture"]), with_incident=False)
    assert att.verdict == "attributed"
    assert command.recorded == []


# ---- reasoning: the model may add intent and narrative, never the verdict ----------


class FakeModel:
    """Valid answers that cite only ids taken from the request payload."""

    def __init__(self, invent_id: bool = False) -> None:
        self.invent_id = invent_id

    def complete(self, task, payload, schema):
        import json

        from sardar.domain.types import ReasoningResult

        ids = payload.get("evidence_ids", [])[:2] + (["LOG-INVENTED-1"] if self.invent_id else [])
        if task == "assess_intent":
            out = {"intent": "mistake", "reason": "limit lowered with no change record", "evidence": ids}
        else:
            out = {"narrative": "Model narrative.", "unknowns": [], "evidence": ids}
        return ReasoningResult(json.dumps(out), out, "claude-sonnet-5-5", 100, 20, None)


def test_model_adds_intent_and_narrative_but_not_the_verdict(load_fixture, case_A):
    data = load_fixture("corrected/" + case_A["fixture"])
    plain, *_ = run_stage(data)
    att, _, command, _ = run_stage(data, reasoning=FakeModel())
    assert att.produced_by == "llm"
    assert att.narrative == "Model narrative." and att.intent == "mistake"
    assert (att.verdict, att.cause) == (plain.verdict, plain.cause)
    assert EventType.GUARDRAIL_TRIGGERED not in [t for t, _ in command.recorded]


def test_invented_evidence_is_rejected_and_rules_text_kept(load_fixture, case_A):
    data = load_fixture("corrected/" + case_A["fixture"])
    plain, *_ = run_stage(data)
    att, _, command, _ = run_stage(data, reasoning=FakeModel(invent_id=True))
    assert att.narrative == plain.narrative and att.produced_by == "rules"
    rejected = [p for t, p in command.recorded if t == EventType.GUARDRAIL_TRIGGERED]
    assert rejected and all(p["layer"] == "output" and p["guard"] == "evidence_exists" for p in rejected)
    assert all("LOG-INVENTED-1" in p["raw"] for p in rejected)  # raw answer preserved


def test_fault_adapter_never_changes_the_attribution(load_fixture, case_A, pset_dir):
    from sardar.adapters.reasoning.fault_adapter import FaultReasoning

    data = load_fixture("corrected/" + case_A["fixture"])
    plain, *_ = run_stage(data)
    fault = FaultReasoning(pset_dir / "fixtures" / "agentic" / "llm-faults.json")
    att, _, command, _ = run_stage(data, reasoning=fault)
    assert (att.verdict, att.cause, att.narrative) == (plain.verdict, plain.cause, plain.narrative)
    assert [t for t, _ in command.recorded].count(EventType.GUARDRAIL_TRIGGERED) == 2


def test_rules_reasoning_keeps_rules_label(load_fixture, case_A):
    from sardar.adapters.reasoning.rules_adapter import RulesReasoning

    att, *_ = run_stage(load_fixture("corrected/" + case_A["fixture"]), reasoning=RulesReasoning())
    assert att.produced_by == "rules" and att.verdict == "attributed"
