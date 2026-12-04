"""The model reads what the rules cannot (statement section 7): unfamiliar log lines, and the owner.

(6) A proxy library's own JSON error that no text rule recognises goes to ``classify_log``. The answer
passes the output guardrail and, when it matches the rules' failure mode, becomes model-produced
evidence on the cause. (8) The model re-reads the dependency graph: agreement is recorded on the cause,
a disagreement names no cause and sends the incident to a human. The rules still decide; no answer
changes a verdict without passing the guardrails, and a rules answer is never a second reading.
"""

import copy
import json

import pytest
from test_stage import run_stage

from sardar.domain.attribution.classify import flag_from_log_text
from sardar.domain.events import EventType
from sardar.domain.types import ReasoningResult

# a proxy library's own JSON error: it says "connection termination", not a response flag
PROXY_LINE = {
    "id": "LOG-PROXY-1",
    "timestamp": "2026-12-03T02:04:05+06:00",
    "service": "payments-api",
    "level": "error",
    "message": json.dumps({"lib": "grpc-envoy-bridge", "event": "stream_closed", "code": 503,
                           "detail": "proxy closed the upstream stream: connection termination, "
                                     "cluster ledger-service at its connection ceiling"}),
    "trace_id": None,
    "request_id": "x-proxy-1",
}


class Model:
    """A stand-in model: answers each task from a table; ``None`` falls back to a valid neutral answer."""

    name = "claude-sonnet-5-5"

    def __init__(self, log=None, owner=None):
        self.log, self.owner, self.calls = log, owner, []

    def complete(self, task, payload, schema):
        self.calls.append((task, payload))
        ids = payload.get("evidence_ids", [])
        if task == "classify_log":
            out = self.log(payload) if self.log else {"failure_mode": "unknown", "reason": "-", "evidence": ids}
        elif task == "attribute":
            out = self.owner(payload) if self.owner else {"verdict": "attributed", "unknowns": [], "evidence": []}
        elif task == "assess_intent":
            out = {"intent": "unknown", "reason": "not judged here", "evidence": []}
        else:
            out = {"narrative": str(payload.get("narrative") or "-"), "unknowns": [], "evidence": []}
        raw = out if isinstance(out, str) else json.dumps(out)
        return ReasoningResult(raw, None if isinstance(out, str) else out,
                               "claude-haiku-5-5" if task == "classify_log" else self.name, 1, 1, None)


def reads_as(mode, cite=True):
    return lambda p: {"failure_mode": mode, "reason": "the proxy closed the stream at the cluster's connection "
                      "ceiling: the circuit breaker, not the upstream", "evidence": p["evidence_ids"] if cite else []}


def owner_reading(caller="payments-api", callee="ledger-service", uninvolved=("kyc-service",), verdict="attributed"):
    def answer(p):
        return {"verdict": verdict, "change_event_id": p["change_event_id"], "caller": caller, "callee": callee,
                "uninvolved": list(uninvolved), "owner_reasoning": "client spans from payments-api fail on calls "
                "to ledger-service; kyc-service calls succeed", "unknowns": [], "evidence": p["evidence_ids"][:1]}
    return answer


@pytest.fixture
def case_a(load_fixture):
    data = copy.deepcopy(load_fixture("corrected/scenario-A.compact.json"))
    data["log_lines"].append(dict(PROXY_LINE))
    return data


@pytest.fixture
def case_i(load_fixture):
    return load_fixture("advanced/scenario-I.json")


def _guardrails(command):
    return [p for t, p in command.recorded if t == EventType.GUARDRAIL_TRIGGERED]


def _notes(att):
    return [e.note for e in att.cause.evidence] if att.cause else []


# ---------------------------------------------------------------- (6) unfamiliar logs
def test_no_rule_reads_connection_termination():
    assert flag_from_log_text(PROXY_LINE["message"]) is None
    assert flag_from_log_text("upstream reset: reset reason: connection termination") is None
    assert flag_from_log_text("reset reason: overflow") == "UO"  # unambiguous wording stays a rule


def test_rule_missed_it_model_read_it_guardrail_passed_it(case_a):
    plain, *_ = run_stage(case_a)
    model = Model(log=reads_as("pool_overflow"))
    att, _, command, store = run_stage(case_a, reasoning=model)
    sent = [p for t, p in model.calls if t == "classify_log"]
    assert [p["evidence_ids"] for p in sent] == [["LOG-PROXY-1"]]  # only the line no rule could read
    assert "<untrusted_data" not in json.dumps(sent)  # wrapping happens in the adapter's prompt, not here
    assert (att.verdict, att.cause.change_event_id) == (plain.verdict, plain.cause.change_event_id)
    read = [e for e in att.cause.evidence if e.id == "LOG-PROXY-1"]
    assert read and "read by the model (claude-haiku-5-5), not by a rule: pool_overflow" in read[0].note
    assert store[read[0].kind]("LOG-PROXY-1") is not None  # the cited line opens
    assert att.produced_by == "llm"
    assert not _guardrails(command)


def test_a_reading_that_disagrees_keeps_the_verdict_and_the_line(case_a):
    plain, *_ = run_stage(case_a)
    att, *_ = run_stage(case_a, reasoning=Model(log=reads_as("upstream_reset")))
    assert (att.verdict, att.cause.change_event_id) == (plain.verdict, plain.cause.change_event_id)
    assert all(e.id != "LOG-PROXY-1" for e in att.cause.evidence)
    assert any("LOG-PROXY-1 as upstream_reset" in u and "manual review" in u for u in att.unknowns)


@pytest.mark.parametrize("answer, guard", [
    (lambda p: {"failure_mode": "pool_overflow", "reason": "x", "evidence": ["LOG-INVENTED-9"]}, "evidence_exists"),
    (lambda p: {"failure_mode": "circuit_breaker_open", "reason": "x", "evidence": p["evidence_ids"]}, "schema"),
    (lambda p: "the pool overflowed", "json_parse"),
    (reads_as("pool_overflow", cite=False), "evidence_scope"),
])
def test_a_bad_reading_is_rejected_and_the_line_preserved(case_a, answer, guard):
    plain, *_ = run_stage(case_a)
    att, _, command, _ = run_stage(case_a, reasoning=Model(log=answer))
    assert (att.verdict, att.cause.change_event_id) == (plain.verdict, plain.cause.change_event_id)
    assert all(e.id != "LOG-PROXY-1" for e in att.cause.evidence)
    rejected = [g for g in _guardrails(command) if g["task"] == "classify_log"]
    assert [g["guard"] for g in rejected] == [guard]
    assert any("LOG-PROXY-1" in u and "manual review" in u for u in att.unknowns)


def test_unknown_reading_marks_the_line_for_manual_review(case_a):
    att, *_ = run_stage(case_a, reasoning=Model(log=reads_as("unknown")))
    assert any("could not map log LOG-PROXY-1" in u for u in att.unknowns)


def test_no_model_no_reading(case_a):
    from sardar.adapters.reasoning.rules_adapter import RulesReasoning

    plain, *_ = run_stage(case_a)
    att, *_ = run_stage(case_a, reasoning=RulesReasoning())
    assert att.cause == plain.cause and att.produced_by == "rules"
    added = [u for u in att.unknowns if u not in plain.unknowns]
    assert not any("LOG-PROXY-1" in u or "model" in u and "rules fallback" not in u for u in added)


# ---------------------------------------------------------------- (8) owner, second reader
def test_owner_agreement_is_recorded_on_the_cause(case_i):
    plain, *_ = run_stage(case_i)
    model = Model(owner=owner_reading())
    att, result, *_ = run_stage(case_i, reasoning=model)
    sent = next(p for t, p in model.calls if t == "attribute")
    assert {"caller": "payments-api", "callee": "kyc-service"} in [
        {k: e[k] for k in ("caller", "callee")} for e in sent["graph"]]  # the sibling is in the graph it reads
    assert "kyc-service" in sent["services"]
    assert (att.verdict, att.cause.change_event_id) == (plain.verdict, plain.cause.change_event_id)
    agree = [n for n in _notes(att) if n.startswith("model agrees")]
    assert agree and "callee ledger-service" in agree[0] and "not involved: kyc-service" in agree[0]
    assert result.proceed


@pytest.mark.parametrize("reading, says", [
    (owner_reading(callee="kyc-service", uninvolved=("ledger-service",)), "kyc-service as the callee"),
    (owner_reading(uninvolved=("kyc-service", "ledger-service")), "calls ledger-service uninvolved"),
    (owner_reading(caller="gateway-edge"), "gateway-edge as the caller"),
    (owner_reading(verdict="declined"), "does not support the top candidate"),
])
def test_owner_disagreement_names_no_cause_and_goes_to_a_human(case_i, reading, says):
    plain, *_ = run_stage(case_i)
    att, result, command, _ = run_stage(case_i, reasoning=Model(owner=reading))
    assert att.verdict == "needs_choice" and att.cause is None
    assert att.candidates and att.candidates[0].change_event_id == plain.cause.change_event_id  # kept for the human
    assert any(says in m for m in att.missing_evidence)
    assert "a human reviews both readings" in att.narrative or att.produced_by == "llm"
    assert not result.proceed  # the runner moves the incident to NEEDS_REVIEW
    assert EventType.CAUSE_DECLINED in [t for t, _ in command.recorded]


def test_owner_reading_without_a_callee_changes_nothing(case_i):
    plain, *_ = run_stage(case_i)
    att, *_ = run_stage(case_i, reasoning=Model(owner=owner_reading(callee=None)))
    assert att.verdict == plain.verdict and att.cause.change_event_id == plain.cause.change_event_id
    assert any("did not name the callee" in u for u in att.unknowns)


def test_owner_reading_with_an_invented_id_is_rejected(case_i):
    plain, *_ = run_stage(case_i)
    bad = lambda p: {**owner_reading(callee="kyc-service")(p), "evidence": ["SPN-INVENTED"]}  # noqa: E731
    att, _, command, _ = run_stage(case_i, reasoning=Model(owner=bad))
    assert att.verdict == plain.verdict and att.cause.change_event_id == plain.cause.change_event_id
    assert [g["guard"] for g in _guardrails(command) if g["task"] == "attribute"] == ["evidence_exists"]


def test_a_rules_answer_is_not_a_second_reading(case_i):
    from sardar.adapters.reasoning.rules_adapter import RulesReasoning

    att, *_ = run_stage(case_i, reasoning=RulesReasoning())
    assert not any(n.startswith("model agrees") for n in _notes(att))
    assert att.verdict == "attributed"
