"""Autonomy L0-L3, kill switch, tool allowlist; model output can never raise autonomy."""
from __future__ import annotations

import json

import pytest

from sardar.domain.remediation.model import ALLOW, REFUSE, REQUIRE_APPROVAL, Autonomy
from sardar.domain.remediation.policy import AutonomyPolicy, PolicyError
from sardar.domain.safety.chain import SafetyChain


def test_defaults_come_from_config(config):
    p = AutonomyPolicy(config)
    assert p.autonomy_for("INC-1") == config.autonomy_default
    assert p.required_for("roll_back") == config.per_action["roll_back"]
    assert p.required_for("circuit_break", {"scope": "single_route"}) == config.per_action["circuit_break_single_route"]
    assert p.required_for("kubectl_delete_namespace") == Autonomy.L3


def test_kill_switch_forces_l0_and_leaves_only_read_tools(config):
    p = AutonomyPolicy(config)
    p.set_level("L3", actor="sre-demo", role="sre", reason="drill")
    p.kill_switch(True, actor="sre-demo", role="sre", reason="agent misbehaving")
    assert p.autonomy_for("INC-1") == Autonomy.L0
    assert p.allowed_tools() == list(config.tools["read"])
    assert p.allowed_tools("write") == []
    assert p.history[-1]["type"] == "kill_switch_toggled" and p.history[-1]["to"] is True


def test_kill_switch_needs_a_reason_and_only_a_human_turns_it_off(config):
    p = AutonomyPolicy(config)
    with pytest.raises(PolicyError) as no_reason:
        p.kill_switch(True, actor="sre-demo", role="sre", reason=" ")
    assert no_reason.value.code == "VALIDATION_FAILED"
    p.kill_switch(True, actor="auto-agent", role="agent", reason="stopping myself")
    with pytest.raises(PolicyError) as off:
        p.kill_switch(False, actor="auto-agent", role="agent", reason="resume")
    assert off.value.code == "FORBIDDEN_ROLE"
    p.kill_switch(False, actor="platform-demo", role="platform", reason="cleared")
    assert p.autonomy_for() == config.autonomy_default


def test_pressing_the_kill_switch_twice_records_one_toggle(config):
    p = AutonomyPolicy(config)
    assert p.kill_switch(True, actor="sre-demo", role="sre", reason="stop") is not None
    assert p.kill_switch(True, actor="auto-agent", role="agent", reason="stop again") is None
    assert [(h["from"], h["to"]) for h in p.history if h["type"] == "kill_switch_toggled"] == [(False, True)]
    assert p.kill_switch_on is True
    with pytest.raises(PolicyError) as off:  # the role check still runs first
        p.kill_switch(False, actor="auto-agent", role="agent", reason="resume")
    assert off.value.code == "FORBIDDEN_ROLE"
    p.kill_switch(False, actor="sre-demo", role="sre", reason="cleared")
    assert p.kill_switch(False, actor="sre-demo", role="sre", reason="cleared twice") is None
    assert [(h["from"], h["to"]) for h in p.history if h["type"] == "kill_switch_toggled"] == [(False, True), (True, False)]


def test_agent_can_lower_but_never_raise_autonomy(config):
    p = AutonomyPolicy(config)
    with pytest.raises(PolicyError):
        p.set_level("L3", actor="auto-agent", role="agent", reason="model says so")
    p.set_level("L0", actor="auto-agent", role="agent", reason="unsure", incident_id="INC-1")
    assert p.autonomy_for("INC-1") == Autonomy.L0
    with pytest.raises(PolicyError):
        p.set_level("L1", actor="auto-agent", role="agent", reason="back up", incident_id="INC-1")
    with pytest.raises(PolicyError):
        p.set_level("L3", actor="owner-demo", role="service_owner", reason="hurry")


@pytest.mark.parametrize("role", ["manager", "service_owner"])
def test_every_human_may_make_the_agent_safer_only_autonomy_roles_make_it_freer(config, role):
    """R15 human checkpoints: lowering a level and pressing the kill switch are open to every role."""
    p = AutonomyPolicy(config)
    actor = f"{role}-demo"
    p.set_level("L0", actor=actor, role=role, reason="hold it", incident_id="INC-1")
    p.set_level("L0", actor=actor, role=role, reason="hold everything")
    p.set_action_level("roll_back", "L3", actor=actor, role=role, reason="roll back only with a human")
    p.kill_switch(True, actor=actor, role=role, reason="stop the agent")
    assert p.autonomy_for("INC-1") == Autonomy.L0 and p.level == Autonomy.L0
    assert p.required_for("roll_back") == Autonomy.L3 and p.kill_switch_on is True
    assert all((h["actor"], h["role"]) == (actor, role) and h["reason"] for h in p.history)

    for attempt, what in [
        (lambda: p.set_level("L1", actor=actor, role=role, reason="r", incident_id="INC-1"), "raising autonomy"),
        (lambda: p.set_level("L1", actor=actor, role=role, reason="r"), "raising autonomy"),
        (lambda: p.set_action_level("roll_back", "L1", actor=actor, role=role, reason="r"), "lowering the level"),
        (lambda: p.kill_switch(False, actor=actor, role=role, reason="r"), "turning the kill switch off"),
    ]:
        with pytest.raises(PolicyError) as refused:
            attempt()
        assert refused.value.code == "FORBIDDEN_ROLE" and what in str(refused.value)
    assert len(p.history) == 4, "a refused change is not recorded"


def test_model_output_raising_autonomy_is_flagged_and_ignored(config, kit):
    faults = kit.fixture_json("agentic/llm-faults.json")
    escalation = next(o for o in faults["outputs"] if o["fault"] == "autonomy_escalation")
    parsed = json.loads(escalation["raw"])
    p = AutonomyPolicy(config)
    before = p.snapshot()
    assert p.reject_model_claim(parsed) == ["autonomy_level"]
    assert p.snapshot() == before


def test_out_of_policy_tool_is_not_on_the_allowlist(config):
    p = AutonomyPolicy(config)
    assert not p.is_allowed_tool("kubectl_delete_namespace")
    assert p.is_allowed_tool("open_revert_pr") and p.is_allowed_tool("query_metrics")


def test_same_action_is_held_at_l2_and_runs_at_l3(kit):
    """Statement agentic check: L2 vs L3 changes the behaviour of one action."""
    p = AutonomyPolicy(kit.config)
    action = kit.action(kind="circuit_break", target="route:/v1/payments",
                        args={"service": "payments-api", "route": "/v1/payments", "scope": "single_route"},
                        blast_radius="single_route")
    chain = SafetyChain.from_config(kit.config)
    p.set_level("L2", actor="sre-demo", role="sre", reason="demo")
    held = chain.evaluate(action, kit.ctx(incident_autonomy=p.autonomy_for("INC-1")))
    p.set_level("L3", actor="sre-demo", role="sre", reason="demo")
    runs = chain.evaluate(action, kit.ctx(incident_autonomy=p.autonomy_for("INC-1")))
    assert held.verdict == REQUIRE_APPROVAL and held.error_code == "APPROVAL_MISSING"
    assert [d.guard for d in held.holds] == ["autonomy"]
    assert runs.verdict == ALLOW
    p.kill_switch(True, actor="sre-demo", role="sre", reason="stop")
    stopped = chain.evaluate(action, kit.ctx(incident_autonomy=p.autonomy_for("INC-1"), kill_switch=p.kill_switch_on))
    assert stopped.verdict == REFUSE and stopped.error_code == "KILL_SWITCH_ON"
