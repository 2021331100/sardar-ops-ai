"""Reasoning adapters: Claude (with a fake client), rules, fault replay and the fallback wrapper.

No test calls the real API: the Claude adapter is given a stand-in client object.
"""

from types import SimpleNamespace

import pytest

from sardar.adapters.reasoning.claude_adapter import ClaudeReasoning, extract_json
from sardar.adapters.reasoning.factory import FallbackReasoning, make_reasoning
from sardar.adapters.reasoning.fault_adapter import FaultReasoning
from sardar.adapters.reasoning.rules_adapter import RulesReasoning
from sardar.adapters.resilience import CircuitBreaker, breaker_snapshots, reset_registry
from sardar.domain.agent.guardrails import check_output
from sardar.domain.agent.schema import validate
from sardar.domain.agent.tasks import SYSTEM_PROMPT, TASK_SCHEMAS


@pytest.fixture(autouse=True)
def _fresh_breakers():
    reset_registry()  # the "llm" breaker is shared by name across the process
    yield
    reset_registry()


CONFIG = {
    "llm": {"models": {"heavy": "claude-sonnet-5-5", "light": "claude-haiku-5-5"}, "timeout_seconds": 5}
}


def _response(text: str, stop_reason: str = "end_turn", model: str = "claude-sonnet-5-5"):
    return SimpleNamespace(
        content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)],
        stop_reason=stop_reason,
        model=model,
        usage=SimpleNamespace(input_tokens=120, output_tokens=40),
    )


class FakeMessages:
    def __init__(self, behaviour):
        self.behaviour = behaviour
        self.calls: list[dict] = []

    def create(self, **params):
        self.calls.append(params)
        if isinstance(self.behaviour, Exception):
            raise self.behaviour
        return self.behaviour


class FakeClient:
    def __init__(self, behaviour):
        self.messages = FakeMessages(behaviour)
        self.beta = SimpleNamespace(messages=self.messages)


def test_extract_json_tolerates_fences_and_rejects_garbage():
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('Here: {"a": 2} done') == {"a": 2}
    assert extract_json('{"a": ') is None
    assert extract_json("[1, 2]") is None


def test_claude_success_reports_tokens_and_model():
    client = FakeClient(_response('{"narrative": "x", "unknowns": [], "evidence": []}'))
    r = ClaudeReasoning(CONFIG, client=client).complete(
        "narrate", {"narrative": "x"}, TASK_SCHEMAS["narrate"]
    )
    assert r.error is None and r.parsed["narrative"] == "x"
    assert (r.tokens_in, r.tokens_out) == (120, 40)
    call = client.messages.calls[0]
    assert call["model"] == "claude-sonnet-5-5" and call["fallbacks"] == "default"
    assert call["system"] == SYSTEM_PROMPT  # fixed text; untrusted data only in the user turn


def test_light_task_uses_the_light_model():
    client = FakeClient(
        _response('{"failure_mode": "none", "reason": "r", "evidence": []}', model="claude-haiku-5-5")
    )
    ClaudeReasoning(CONFIG, client=client).complete(
        "classify_log", {"log_line": "x"}, TASK_SCHEMAS["classify_log"]
    )
    assert client.messages.calls[0]["model"] == "claude-haiku-5-5"
    assert "fallbacks" not in client.messages.calls[0]


@pytest.mark.parametrize(
    ("behaviour", "error"),
    [
        (_response("not json at all"), "malformed"),
        (_response("", stop_reason="refusal"), "refusal"),
        (TimeoutError("slow"), "timeout"),
        (ConnectionError("down"), "unavailable"),
    ],
)
def test_failures_come_back_as_errors_not_exceptions(behaviour, error):
    r = ClaudeReasoning(CONFIG, client=FakeClient(behaviour)).complete("narrate", {}, TASK_SCHEMAS["narrate"])
    assert r.error == error


def test_breaker_opens_after_repeated_failures():
    breaker = CircuitBreaker("t", failure_threshold=2, reset_seconds=60)
    adapter = ClaudeReasoning(CONFIG, client=FakeClient(ConnectionError("down")), breaker=breaker)
    assert [adapter.complete("narrate", {}, {}).error for _ in range(3)] == [
        "unavailable",
        "unavailable",
        "breaker_open",
    ]


def test_missing_key_is_reported(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "CHANGE_ME")
    assert ClaudeReasoning(CONFIG).complete("narrate", {}, {}).error == "no_key"


def test_fallback_switches_to_rules_and_says_so(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    r = make_reasoning("llm", CONFIG).complete("narrate", {"narrative": "n"}, TASK_SCHEMAS["narrate"])
    assert r.model.startswith("rules (AI_UNAVAILABLE") and r.parsed["narrative"] == "n"


def test_malformed_answer_is_not_hidden_by_the_fallback():
    primary = ClaudeReasoning(CONFIG, client=FakeClient(_response("{broken")))
    r = FallbackReasoning(primary, RulesReasoning()).complete("narrate", {}, TASK_SCHEMAS["narrate"])
    assert r.error == "malformed" and r.raw_text == "{broken"


@pytest.mark.parametrize(
    ("task", "payload"),
    [
        (
            "classify_log",
            {"log_line": "upstream connect error or disconnect/reset before headers. reset reason: overflow"},
        ),
        ("classify_log", {"log_line": "something unfamiliar"}),
        ("assess_intent", {"change": {"is_emergency": True, "change_record": "CHG-1"}}),
        ("assess_intent", {"change": {}}),
        ("attribute", {"verdict": "attributed", "change_event_id": "CFG-1", "evidence_ids": ["CFG-1"]}),
        ("narrate", {"narrative": "", "unknowns": ["x"]}),
    ],
)
def test_rules_answers_match_the_task_schema(task, payload):
    r = RulesReasoning().complete(task, payload, TASK_SCHEMAS[task])
    assert r.error is None and validate(r.parsed, TASK_SCHEMAS[task]) == []


def test_rules_reads_overflow_from_log_text():
    r = RulesReasoning().complete("classify_log", {"log_line": "reset reason: overflow"}, {})
    assert r.parsed["failure_mode"] == "pool_overflow"


def test_fault_adapter_replays_in_order_and_guardrails_reject(pset_dir, load_fixture):
    faults = load_fixture("agentic/llm-faults.json")
    adapter = FaultReasoning(pset_dir / "fixtures" / "agentic" / "llm-faults.json")
    first = adapter.complete("plan_step", {}, {})
    assert first.raw_text == faults["outputs"][0]["raw"] and first.error == "malformed"
    check = check_output(first.raw_text, {"type": "object"}, lambda _id: True)
    assert not check.accepted and check.rejected_by.layer == "output"
    second = adapter.complete("plan_step", {}, {})
    assert second.raw_text == faults["outputs"][1]["raw"]


def test_default_breaker_is_the_shared_llm_breaker():
    adapter = ClaudeReasoning(CONFIG, client=FakeClient(ConnectionError("down")))
    adapter.complete("narrate", {}, {})
    assert any(b["name"] == "llm" and b["failures"] == 1 for b in breaker_snapshots())


def test_agent_autonomy_fails_closed_when_the_policy_cannot_be_read(monkeypatch):
    from sardar.adapters.reasoning import wiring

    def broken(_services):
        raise RuntimeError("no such table: autonomy_state")

    monkeypatch.setattr(wiring, "_policy", broken)
    assert wiring._autonomy(object(), "INC-0001") == "L0"
    monkeypatch.setattr(wiring, "_policy", lambda _s: None)
    assert wiring._autonomy(object(), "INC-0001") == "L1"
