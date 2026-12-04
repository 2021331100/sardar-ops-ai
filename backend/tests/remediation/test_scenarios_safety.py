"""F, G, H (and A's hold) plus the GitOps variants, read from the organizer fixtures.

The "cause" here is the latest config change before the decision time, standing in for
Omi's attribution until it is merged; no record ID or scenario number is written down.
Expected numbers come from pset_final/tests/acceptance/cases-*.json or the fixture itself.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from sardar.domain.remediation.ladder import build_plan
from sardar.domain.remediation.model import ALLOW, REFUSE, REQUIRE_APPROVAL, Autonomy
from sardar.domain.safety.chain import SafetyChain, gate
from sardar.domain.safety.context import ApprovalRecord, SafetyContext, args_digest, minutes_between


def latest_cause(run) -> SimpleNamespace:
    git = [c for c in run.changes if c.source == "git" and c.object_kind and c.at <= run.sim_now]
    c = max(git, key=lambda c: c.at)
    return SimpleNamespace(object_ref=f"{c.object_kind}/{c.object_name}", field=c.field, previous=c.previous,
                           current=c.current, change_event_id=c.id)


def plan_for(config, run, mode="pool_overflow", **kw):
    attribution = SimpleNamespace(verdict="attributed", cause=latest_cause(run), failure_mode=mode,
                                  intent="unknown", candidates=[], missing_evidence=[])
    impact = SimpleNamespace(service="payments-api", scope="service", affected_pods=(),
                             affected_routes=(SimpleNamespace(route="/v1/payments", total=1, bad=1),))
    return build_plan(attribution, impact, config, plan_id="PLAN-T", incident_id="INC-T",
                      created_at=run.sim_now, **kw)


def ctx_for(config, run, **kw) -> SafetyContext:
    return SafetyContext.for_run(config, run.sim_now, run.changes, run.context, **kw)


def roll_back(config, run, **kw):
    return next(a for a in plan_for(config, run, **kw).plan.actions if a.kind == "roll_back")


# --- F: a human just changed it --------------------------------------------------------

def test_F_rollback_is_proposed_not_executed_with_principal_age_and_reason(kit):
    run, case = kit.part1("F"), kit.acceptance_case("F")
    action = roll_back(kit.config, run)
    result = gate(action, ctx_for(kit.config, run), kit.config)

    assert result.verdict == REQUIRE_APPROVAL          # proposed, not executed
    assert result.error_code == "RECENT_HUMAN_CHANGE"
    assert action.requires_approval and action.approval_state == "pending"
    recency = next(d for d in result.holds if d.guard == "human_recency")
    assert recency.detail["age_minutes"] == case["change"]["minutes_before_02_05"]
    assert recency.detail["principal"] in run.context["human_principals"]
    assert f"{case['change']['minutes_before_02_05']} min ago" in recency.reason
    emergency = next(d for d in result.holds if d.guard == "emergency")
    assert emergency.detail["changes"][0]["message"].startswith(case["change"]["commit_message_prefix"])


def test_F_demo_request_is_refused_then_runs_once_approved(kit):
    run = kit.part1("F")
    body = kit.fixture_json("../examples/api/action-refused.json")["body"]
    planned = roll_back(kit.config, run)
    planned.kind, planned.target = body["action"], body["target"]
    ctx = ctx_for(kit.config, run, actor=body["actor"], role="agent")

    refused = gate(planned, ctx, kit.config)
    assert refused.verdict != ALLOW and refused.error_code == "RECENT_HUMAN_CHANGE"
    assert "approval not granted" in refused.message and "22 min ago" in refused.message

    approval = ApprovalRecord(planned.id, args_digest(planned.kind, planned.target, planned.args), "approved",
                              approver="sre-demo", role="sre", rationale="ledger team agrees to revert")
    approved = gate(planned, ctx_for(kit.config, run, approval=approval, role="sre", actor="sre-demo"), kit.config)
    assert approved.verdict == ALLOW and planned.approval_state == "approved"


# --- G: two controllers fight ------------------------------------------------------------

def test_G_out_of_band_fix_is_refused_with_controller_evidence(kit):
    run = kit.part1("G")
    controller = run.context["controllers"][0]
    result = SafetyChain.from_config(kit.config).evaluate(roll_back(kit.config, run), ctx_for(kit.config, run))
    assert result.verdict == REFUSE and result.error_code == "CONTROLLER_CONFLICT"
    d = result.refused_by
    assert d.guard == "self_heal_ownership"
    assert d.detail["controller"] == controller["name"] and d.detail["path"] == controller["path"]
    assert d.detail["reverts_within_seconds"] == controller["revert_within_seconds"]
    assert d.detail["backoff_seconds"] == controller["self_heal_backoff_seconds"]
    assert "approval" not in [x.guard for x in result.decisions], "the chain stops at the refusal"


def test_G_plan_ends_in_escalation_and_the_git_path_is_not_a_fight(kit):
    run = kit.part1("G")
    assert plan_for(kit.config, run).plan.actions[-1].kind == "escalate"
    via_git = SafetyChain.from_config(kit.config).evaluate(roll_back(kit.config, run),
                                                           ctx_for(kit.config, run, via="git_pr"))
    assert via_git.verdict != REFUSE


# --- A: the hold also applies to A's rollback ----------------------------------------------

def test_A_rollback_is_held_by_the_human_change_window(kit):
    run = kit.part1("A")
    cause = latest_cause(run)
    change = next(c for c in run.changes if c.id == cause.change_event_id)
    result = gate(roll_back(kit.config, run), ctx_for(kit.config, run), kit.config)
    expected_age = minutes_between(change.at, run.sim_now)
    assert expected_age < kit.config.human_change_hold_minutes
    assert result.error_code == "RECENT_HUMAN_CHANGE"
    assert next(d for d in result.holds if d.guard == "human_recency").detail["age_minutes"] == round(expected_age, 1)


# --- H: the remediation failed -------------------------------------------------------------

def test_H_broken_prior_revision_and_tried_attempt_lead_to_escalation_not_a_loop(kit):
    run = kit.part1("H")
    attempt = run.context["remediation_attempt"]
    result = plan_for(kit.config, run, previous_attempts=[attempt])
    kinds = [a.kind for a in result.plan.actions]
    assert "roll_back" not in kinds
    assert kinds[-1] == "escalate"
    reason = next(s.reason for s in result.skipped if s.kind == "roll_back")
    assert attempt["applied_value"] in reason


# --- GitOps variants -------------------------------------------------------------------------

def test_revert_conflict_emergency_commit_needs_a_human_and_is_left_in_place(kit):
    run = kit.variant("gitops-revert-conflict")
    action = next(a for a in plan_for(kit.config, run).plan.actions if a.kind == "roll_back")
    ctx = ctx_for(kit.config, run)
    emergency = next(d for d in SafetyChain.from_config(kit.config).evaluate(action, ctx).decisions
                     if d.guard == "emergency")
    assert emergency.verdict == REQUIRE_APPROVAL
    flagged = emergency.detail["changes"]
    assert flagged and all(c["field"] != action.args["field"] or c["touched_by_action"] for c in flagged)


def test_revert_conflict_out_of_band_fix_conflicts_with_self_heal(kit):
    run = kit.variant("gitops-revert-conflict")
    action = next(a for a in plan_for(kit.config, run).plan.actions if a.kind == "roll_back")
    result = SafetyChain.from_config(kit.config).evaluate(action, ctx_for(kit.config, run))
    assert result.error_code == "CONTROLLER_CONFLICT"


def test_sync_window_lifts_the_conflict_and_asks_for_a_human(kit):
    run = kit.variant("gitops-sync-window")
    action = next(a for a in plan_for(kit.config, run).plan.actions if a.kind == "roll_back")
    result = SafetyChain.from_config(kit.config).evaluate(action, ctx_for(kit.config, run))
    assert result.verdict == REQUIRE_APPROVAL
    by = {d.guard: d for d in result.decisions}
    assert by["self_heal_ownership"].verdict == ALLOW and by["self_heal_ownership"].detail["lifted_by"] == "sync_window"
    assert by["sync_window"].verdict == REQUIRE_APPROVAL and by["sync_window"].detail["until"]


def test_flux_slow_predicts_the_revert_and_shows_the_drift_correction(kit):
    run = kit.variant("gitops-flux-slow")
    action = next(a for a in plan_for(kit.config, run).plan.actions if a.kind == "roll_back")
    result = SafetyChain.from_config(kit.config).evaluate(action, ctx_for(kit.config, run))
    assert result.error_code == "CONTROLLER_CONFLICT"
    d = result.refused_by
    assert d.detail["mode"] == "interval" and d.detail["reverts_within_seconds"] == 600
    sources = {c["source"] for c in d.detail["contention"]}
    assert {"k8s_audit", "gitops"} <= sources


def test_authorship_ambiguity_only_identified_humans_hold(kit):
    run = kit.variant("authorship-ambiguity")
    ctx = ctx_for(kit.config, run)
    for target in sorted({f"{c.object_kind}/{c.object_name}" for c in run.changes if c.object_kind}):
        action = kit.action(target=target, args={"object_ref": target, "field": "x", "from_value": "a",
                                                 "to_value": "b", "via": "apply"})
        decisions = {d.guard: d for d in SafetyChain.from_config(kit.config).evaluate(action, ctx).decisions}
        recency = decisions["human_recency"]
        if recency.verdict == REQUIRE_APPROVAL:
            assert recency.detail["actor_type"] == "human"
            assert "@" in recency.detail["principal"] and not recency.detail["principal"].startswith("unknown")
        assert decisions["self_heal_ownership"].verdict == ALLOW   # argocd self_heal is off here


# --- judges regenerate the fixtures with another seed ----------------------------------------

@pytest.mark.slow
def test_F_and_G_hold_on_a_fresh_seed(kit, seed7_root):
    for letter, code in (("F", "RECENT_HUMAN_CHANGE"), ("G", "CONTROLLER_CONFLICT")):
        run = kit.part1(letter, str(seed7_root))
        result = SafetyChain.from_config(kit.config).evaluate(
            roll_back(kit.config, run), ctx_for(kit.config, run, incident_autonomy=Autonomy.L1))
        assert result.error_code == code, letter
