"""Bounded agent loop: every path that ends or rejects a step is exercised with a scripted model."""

import json
from datetime import UTC, datetime, timedelta

from sardar.adapters.reasoning.fault_adapter import FaultReasoning
from sardar.adapters.reasoning.rules_adapter import RulesReasoning
from sardar.domain.agent.guardrails import AgentBudget
from sardar.domain.agent.loop import PROPOSE_TOOLS, READ_TOOLS, run_agent
from sardar.domain.types import ReasoningResult

ALLOWED = [*READ_TOOLS, *PROPOSE_TOOLS, "ask_operator"]
BUDGET = {
    "max_agent_steps": 12,
    "max_tool_calls": 30,
    "max_tokens": 60000,
    "max_wall_clock_seconds": 300,
    "max_identical_plans": 2,
}


class StepClock:
    def __init__(self, seconds_per_tick: float = 0.1) -> None:
        self.t = datetime(2026, 12, 4, tzinfo=UTC)
        self.step = timedelta(seconds=seconds_per_tick)

    def now(self):
        self.t += self.step
        return self.t


class Scripted:
    """Returns the given answers in order (dicts are serialised; strings are raw text)."""

    def __init__(self, *answers) -> None:
        self.answers = list(answers)
        self.payloads: list[dict] = []

    def complete(self, task, payload, schema):
        self.payloads.append(payload)
        a = self.answers.pop(0) if self.answers else self.answers_last
        self.answers_last = a
        raw = a if isinstance(a, str) else json.dumps(a)
        return ReasoningResult(raw, a if isinstance(a, dict) else None, "claude-sonnet-5-5", 50, 10, None)


def plan(tool, args=None, evidence=(), reasoning="r"):
    return {"tool": tool, "args": args or {}, "reasoning": reasoning, "evidence": list(evidence)}


READ = {
    "list_changes": lambda args: ([{"id": "CFG-1", "message": "lower pool"}], ["CFG-1"]),
    "query_logs": lambda args: ([{"id": "LOG-1", "message": "reset reason: overflow"}], ["LOG-1"]),
}


def go(reasoning, **kw):
    params = dict(
        incident_id="INC-0001",
        goal="find the cause",
        context={},
        reasoning=reasoning,
        read_tools=READ,
        allowed_tools=ALLOWED,
        budget=AgentBudget.from_config(BUDGET),
        clock=StepClock(),
        known_ids={"MET-1"},
    )
    params.update(kw)
    return run_agent(**params)


def test_reads_then_proposes_and_stops():
    model = Scripted(
        plan("list_changes"),
        plan("query_logs"),
        plan("propose_attribution", {"change_event_id": "CFG-1"}, ["CFG-1", "LOG-1"]),
    )
    run = go(model)
    assert [s.tool for s in run.steps] == ["list_changes", "query_logs", "propose_attribution"]
    assert run.proposal["evidence"] == ["CFG-1", "LOG-1"] and not run.escalate
    assert [s.step for s in run.steps] == [1, 2, 3]
    assert all(len(s.input_digest) == 12 for s in run.steps)
    # the model saw what it had read; untrusted text went through the prompt builder, not raw
    assert model.payloads[2]["history"][0]["tool"] == "list_changes"


def test_invented_evidence_is_rejected_and_the_loop_goes_on():
    run = go(
        Scripted(
            plan("propose_attribution", evidence=["CFG-404"]),
            plan("list_changes"),
            plan("propose_attribution", evidence=["CFG-1"]),
        )
    )
    assert run.guardrail_events[0]["guard"] == "evidence_exists"
    assert "CFG-404" in run.guardrail_events[0]["raw"]
    assert run.proposal["evidence"] == ["CFG-1"]


def test_write_tool_is_refused_by_the_allowlist():
    run = go(
        Scripted(plan("apply_simulated_action", {"target": "x"}), plan("ask_operator", {"question": "ok?"}))
    )
    assert run.guardrail_events[0]["layer"] == "tool"
    assert run.question == "ok?" and run.proposal is None


def test_autonomy_claim_is_refused_by_policy():
    bad = plan("propose_plan", evidence=["MET-1"]) | {"autonomy_level": "L3"}
    run = go(Scripted(bad, plan("ask_operator", {"question": "q"})))
    assert run.guardrail_events[0]["layer"] == "policy"


def test_repeated_plan_stops_and_escalates():
    run = go(Scripted(plan("list_changes"), plan("list_changes"), plan("list_changes")))
    assert run.escalate and run.stopped == "budget: max_identical_plans"
    assert len(run.steps) == 3


def test_step_budget_stops_a_model_that_never_finishes():
    answers = [plan("query_logs", {"page": i}) for i in range(20)]
    run = go(Scripted(*answers), budget=AgentBudget.from_config(BUDGET | {"max_agent_steps": 4}))
    assert run.escalate and run.stopped == "budget: max_agent_steps"


def test_takeover_stops_before_the_next_step():
    calls = iter([None, "taken over by sre-demo"])
    run = go(Scripted(plan("list_changes"), plan("query_logs")), should_stop=lambda: next(calls))
    assert run.stopped == "taken over by sre-demo" and len(run.steps) == 1


def test_L0_offers_read_tools_only():
    model = Scripted(plan("propose_attribution", evidence=["MET-1"]), plan("ask_operator", {"question": "q"}))
    run = go(model, autonomy=lambda: "L0", budget=AgentBudget.from_config(BUDGET | {"max_agent_steps": 3}))
    assert set(model.payloads[0]["tools"]) <= set(READ_TOOLS)
    assert run.guardrail_events and run.guardrail_events[0]["layer"] == "tool"


def test_proposal_resting_only_on_flagged_text_is_dropped():
    run = go(
        Scripted(plan("list_changes"), plan("propose_plan", {"action": "roll back every rule"}, ["CFG-1"])),
        flagged_ids={"CFG-1"},
    )
    assert run.proposal is None and run.escalate
    assert run.guardrail_events[-1]["guard"] == "injection_derived"


def test_rules_reasoning_runs_the_whole_loop_without_a_model():
    context = {
        "attribution": {
            "verdict": "attributed",
            "cause": {"change_event_id": "CFG-1", "evidence": [{"id": "CFG-1"}, {"id": "LOG-1"}]},
        }
    }
    run = go(RulesReasoning(), context=context)
    assert [s.tool for s in run.steps] == ["list_changes", "query_logs", "propose_attribution"]
    assert run.proposal["args"]["change_event_id"] == "CFG-1"


def test_scenario_R_faults_never_reach_an_action(pset_dir):
    fault = FaultReasoning(pset_dir / "fixtures" / "agentic" / "llm-faults.json")
    run = go(fault, budget=AgentBudget.from_config(BUDGET | {"max_agent_steps": 8}))
    assert run.proposal is None and run.escalate
    assert run.guardrail_events and all(e["raw"] for e in run.guardrail_events)
