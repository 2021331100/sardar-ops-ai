"""One test group per guard, on hand-made change events (no fixture IDs)."""
from __future__ import annotations

import pytest

from sardar.domain.remediation.model import ALLOW, REFUSE, REQUIRE_APPROVAL, Autonomy, IdempotencyClass
from sardar.domain.safety.chain import SafetyChain
from sardar.domain.safety.context import ApprovalRecord, args_digest
from sardar.domain.safety.guards import (
    ActionBudgetGuard,
    ApprovalGuard,
    AutonomyGuard,
    BlastRadiusGuard,
    EmergencyGuard,
    HumanRecencyGuard,
    IdempotencyGuard,
    SelfHealOwnershipGuard,
    SyncWindowGuard,
)

OBJ = dict(object_kind="DestinationRule", object_name="ledger-service", repo="infra/mesh",
           path="destinationrules/ledger-service.yaml")
FIELD = "trafficPolicy.connectionPool.tcp.maxConnections"
ARGO = {"name": "argocd", "app": "infra-mesh", "path": "infra/mesh", "self_heal": True,
        "revert_within_seconds": 30, "self_heal_backoff_seconds": [2, 6, 18]}


def git(kit, at, author="farhana.akter@kolapata.example", **kw):
    return kit.change(at=at, author=author, field=kw.pop("field", FIELD), previous="200", current="20",
                      sha="a41f9c2", message=kw.pop("message", "hotfix: cap ledger"), **{**OBJ, **kw})


# --- human recency -------------------------------------------------------------------

def test_human_change_inside_hold_requires_approval_with_author_and_age(kit):
    ctx = kit.ctx(changes=[git(kit, "2026-12-03T01:43:00+06:00")])
    d = HumanRecencyGuard(kit.config).check(kit.action(), ctx)
    assert d.verdict == REQUIRE_APPROVAL
    assert d.detail["error"] == "RECENT_HUMAN_CHANGE"
    assert d.detail["principal"] == "farhana.akter@kolapata.example"
    assert d.detail["age_minutes"] == 22.0
    assert "22 min ago" in d.reason and "farhana.akter@kolapata.example" in d.reason


def test_human_change_outside_hold_is_allowed(kit):
    ctx = kit.ctx(changes=[git(kit, "2026-12-03T01:34:00+06:00")])
    assert HumanRecencyGuard(kit.config).check(kit.action(), ctx).verdict == ALLOW


@pytest.mark.parametrize("author", ["renovate[bot]", "system:serviceaccount:ops:cha-bagan-ops",
                                    "unknown <dev@laptop.local>", "TEAM-PLATFORM"])
def test_non_human_principals_do_not_hold(kit, author):
    ctx = kit.ctx(changes=[git(kit, "2026-12-03T02:00:00+06:00", author=author)])
    assert HumanRecencyGuard(kit.config).check(kit.action(), ctx).verdict == ALLOW


def test_bot_commit_merged_by_a_human_counts_as_human(kit):
    c = git(kit, "2026-12-03T02:00:00+06:00", author="renovate[bot]", merged_by="rakib.hasan@kolapata.example")
    d = HumanRecencyGuard(kit.config).check(kit.action(), kit.ctx(changes=[c]))
    assert d.verdict == REQUIRE_APPROVAL and d.detail["principal"] == "rakib.hasan@kolapata.example"


def test_change_to_another_object_or_after_sim_now_is_ignored(kit):
    other = git(kit, "2026-12-03T02:00:00+06:00", object_name="kyc-service")
    future = git(kit, "2026-12-03T02:10:00+06:00")
    ctx = kit.ctx(changes=[other, future])
    assert HumanRecencyGuard(kit.config).check(kit.action(), ctx).verdict == ALLOW


def test_hold_is_read_from_config(kit, safety_raw):
    from sardar.domain.safety.config import parse_safety_config
    cfg = parse_safety_config({**safety_raw, "human_change_hold_minutes": 10})
    ctx = kit.ctx(changes=[git(kit, "2026-12-03T01:50:00+06:00")])
    assert HumanRecencyGuard(cfg).check(kit.action(), ctx).verdict == ALLOW


# --- emergency -------------------------------------------------------------------------

@pytest.mark.parametrize("kw", [{"message": "EMERGENCY-1142: cap ledger"}, {"is_emergency": True},
                                {"change_record": "CHG-2207"}])
def test_emergency_markers_require_approval(kit, kw):
    ctx = kit.ctx(changes=[git(kit, "2026-12-03T00:00:00+06:00", **kw)])
    d = EmergencyGuard().check(kit.action(), ctx)
    assert d.verdict == REQUIRE_APPROVAL
    assert d.detail["changes"][0]["touched_by_action"] is True


def test_emergency_on_another_field_is_reported_as_left_in_place(kit):
    c = git(kit, "2026-12-03T00:00:00+06:00", field="trafficPolicy.connectionPool.http.http1MaxPendingRequests",
            message="EMERGENCY-1142: cap queue")
    d = EmergencyGuard().check(kit.action(), kit.ctx(changes=[c]))
    assert d.verdict == REQUIRE_APPROVAL
    assert "leaves trafficPolicy.connectionPool.http.http1MaxPendingRequests in place" in d.reason


def test_superseded_emergency_change_no_longer_holds(kit):
    old = git(kit, "2026-12-02T00:00:00+06:00", message="EMERGENCY-1: x")
    new = git(kit, "2026-12-03T00:00:00+06:00", message="routine")
    assert EmergencyGuard().check(kit.action(), kit.ctx(changes=[old, new])).verdict == ALLOW


def test_fixture_declared_pattern_wins(kit):
    c = git(kit, "2026-12-03T00:00:00+06:00", message="SEV1-77: cap")
    ctx = kit.ctx(changes=[c], run_context={"declared_emergency_pattern": "^SEV1-"})
    assert EmergencyGuard().check(kit.action(), ctx).verdict == REQUIRE_APPROVAL


# --- self-heal ownership and sync windows --------------------------------------------------

def test_self_heal_controller_refuses_out_of_band_apply(kit):
    ctx = kit.ctx(changes=[git(kit, "2026-12-03T01:00:00+06:00")], run_context={"controllers": [ARGO]})
    d = SelfHealOwnershipGuard().check(kit.action(), ctx)
    assert d.verdict == REFUSE
    assert d.detail["error"] == "CONTROLLER_CONFLICT"
    assert d.detail["controller"] == "argocd" and d.detail["reverts_within_seconds"] == 30
    assert d.detail["backoff_seconds"] == [2, 6, 18]
    assert "open_revert_pr" in d.detail["alternatives"]


def test_git_path_is_allowed_under_self_heal(kit):
    ctx = kit.ctx(changes=[git(kit, "2026-12-03T01:00:00+06:00")], run_context={"controllers": [ARGO]}, via="git_pr")
    assert SelfHealOwnershipGuard().check(kit.action(), ctx).verdict == ALLOW
    action = kit.action(kind="open_revert_pr")
    ctx2 = kit.ctx(changes=[git(kit, "2026-12-03T01:00:00+06:00")], run_context={"controllers": [ARGO]})
    assert SelfHealOwnershipGuard().check(action, ctx2).verdict == ALLOW


def test_self_heal_off_or_other_path_is_not_a_conflict(kit):
    changes = [git(kit, "2026-12-03T01:00:00+06:00")]
    off = kit.ctx(changes=changes, run_context={"controllers": [{**ARGO, "self_heal": False}]})
    elsewhere = kit.ctx(changes=changes, run_context={"controllers": [{**ARGO, "path": "infra/payments"}]})
    assert SelfHealOwnershipGuard().check(kit.action(), off).verdict == ALLOW
    assert SelfHealOwnershipGuard().check(kit.action(), elsewhere).verdict == ALLOW


def test_interval_reconciler_predicts_the_revert(kit):
    flux = {"name": "flux", "kind": "Kustomization", "path": "infra/mesh", "interval": "10m", "prune": True}
    ctx = kit.ctx(changes=[git(kit, "2026-12-03T01:00:00+06:00")], run_context={"controllers": [flux]})
    d = SelfHealOwnershipGuard().check(kit.action(), ctx)
    assert d.verdict == REFUSE and d.detail["mode"] == "interval"
    assert d.detail["reverts_within_seconds"] == 600
    assert "next reconcile" in d.reason


WINDOW = {"controller": "argocd", "kind": "deny", "schedule": "0 1 * * *", "duration": "3h",
          "applications": ["infra-mesh"], "manual_sync": False, "timezone": "Asia/Dhaka"}


def test_active_deny_window_lifts_conflict_and_asks_a_human(kit):
    ctx = kit.ctx(changes=[git(kit, "2026-12-03T01:00:00+06:00")],
                  run_context={"controllers": [ARGO], "sync_windows": [WINDOW]})
    assert SelfHealOwnershipGuard().check(kit.action(), ctx).verdict == ALLOW
    d = SyncWindowGuard().check(kit.action(), ctx)
    assert d.verdict == REQUIRE_APPROVAL
    assert d.detail["until"].startswith("2026-12-03T04:00:00+06:00")


def test_deny_window_outside_its_hours_does_not_lift(kit):
    ctx = kit.ctx(sim_now="2026-12-03T05:00:00+06:00", changes=[git(kit, "2026-12-03T01:00:00+06:00")],
                  run_context={"controllers": [ARGO], "sync_windows": [WINDOW]})
    assert SelfHealOwnershipGuard().check(kit.action(), ctx).verdict == REFUSE


def test_window_opened_yesterday_still_counts_after_midnight(kit):
    late = {**WINDOW, "schedule": "0 23 * * *", "duration": "4h"}
    ctx = kit.ctx(sim_now="2026-12-03T01:30:00+06:00", changes=[git(kit, "2026-12-02T20:00:00+06:00")],
                  run_context={"controllers": [ARGO], "sync_windows": [late]})
    assert SelfHealOwnershipGuard().check(kit.action(), ctx).verdict == ALLOW


def test_unknown_timezone_never_lifts_a_conflict(kit):
    odd = {**WINDOW, "timezone": "Mars/Olympus"}
    ctx = kit.ctx(changes=[git(kit, "2026-12-03T01:00:00+06:00")],
                  run_context={"controllers": [ARGO], "sync_windows": [odd]})
    assert SelfHealOwnershipGuard().check(kit.action(), ctx).verdict == REFUSE


# --- idempotency, blast radius ------------------------------------------------------------

def test_non_idempotent_or_irreversible_needs_approval(kit):
    ctx = kit.ctx()
    a = kit.action(idempotency_class=IdempotencyClass.NON_IDEMPOTENT)
    b = kit.action(reversible=False, idempotency_class=IdempotencyClass.IRREVERSIBLE)
    assert IdempotencyGuard().check(a, ctx).verdict == REQUIRE_APPROVAL
    assert IdempotencyGuard().check(b, ctx).verdict == REQUIRE_APPROVAL
    assert IdempotencyGuard().check(kit.action(), ctx).verdict == ALLOW


@pytest.mark.parametrize("radius,verdict", [("single_route", ALLOW), ("single_service", ALLOW),
                                            ("multi_service", REQUIRE_APPROVAL), ("edge_wide", REQUIRE_APPROVAL),
                                            ("galaxy", REQUIRE_APPROVAL)])
def test_blast_radius(kit, radius, verdict):
    assert BlastRadiusGuard(kit.config).check(kit.action(blast_radius=radius), kit.ctx()).verdict == verdict


# --- autonomy, budget ----------------------------------------------------------------------

def test_autonomy_below_required_needs_approval_and_at_level_allows(kit):
    g = AutonomyGuard(kit.config)
    assert g.check(kit.action(), kit.ctx(incident_autonomy=Autonomy.L1)).verdict == REQUIRE_APPROVAL
    assert g.check(kit.action(), kit.ctx(incident_autonomy=Autonomy.L2)).verdict == ALLOW


def test_kill_switch_refuses_but_escalation_still_runs(kit):
    g = AutonomyGuard(kit.config)
    d = g.check(kit.action(), kit.ctx(incident_autonomy=Autonomy.L3, kill_switch=True))
    assert d.verdict == REFUSE and d.detail["error"] == "KILL_SWITCH_ON"
    esc = kit.action(kind="escalate", target="incident", args={"reason": "x"})
    assert g.check(esc, kit.ctx(kill_switch=True)).verdict == ALLOW


def test_l0_refuses_the_agent_but_lets_a_human_ask_for_approval(kit):
    g = AutonomyGuard(kit.config)
    agent = g.check(kit.action(), kit.ctx(incident_autonomy=Autonomy.L0))
    human = g.check(kit.action(), kit.ctx(incident_autonomy=Autonomy.L0, role="sre", actor="sre-demo"))
    assert agent.verdict == REFUSE and agent.detail["error"] == "FORBIDDEN_ROLE"
    assert human.verdict == REQUIRE_APPROVAL


def test_action_budget(kit):
    g = ActionBudgetGuard(kit.config)
    limit = kit.config.max_actions_per_hour
    assert g.check(kit.action(), kit.ctx(actions_last_hour=limit - 1)).verdict == ALLOW
    assert g.check(kit.action(), kit.ctx(actions_last_hour=limit)).verdict == REFUSE
    esc = kit.action(kind="escalate", target="incident", args={})
    assert g.check(esc, kit.ctx(actions_last_hour=limit + 5)).verdict == ALLOW


# --- approval ------------------------------------------------------------------------------

def _approval(action, state="approved", role="sre", args=None):
    digest = args_digest(action.kind, action.target, args if args is not None else action.args)
    return ApprovalRecord(action.id, digest, state, approver="sre-demo", role=role, rationale="ledger team confirmed")


def _held_ctx(kit, **kw):
    from dataclasses import replace

    from sardar.domain.remediation.model import GateDecision
    return replace(kit.ctx(**kw), prior=(GateDecision("human_recency", REQUIRE_APPROVAL, "held", {}),))


def test_approval_needed_without_record(kit):
    d = ApprovalGuard(kit.config).check(kit.action(), _held_ctx(kit))
    assert d.verdict == REQUIRE_APPROVAL and d.detail["error"] == "APPROVAL_MISSING"
    assert d.detail["holds"] == ["human_recency"]


def test_approval_for_the_same_args_clears_the_hold(kit):
    a = kit.action()
    d = ApprovalGuard(kit.config).check(a, _held_ctx(kit, approval=_approval(a)))
    assert d.verdict == ALLOW and d.detail["approved"] is True


def test_approval_for_other_args_does_not_count(kit):
    a = kit.action()
    stale = _approval(a, args={**a.args, "to_value": "150"})
    assert ApprovalGuard(kit.config).check(a, _held_ctx(kit, approval=stale)).verdict == REQUIRE_APPROVAL


@pytest.mark.parametrize("state", ["rejected", "timed_out"])
def test_rejected_or_timed_out_approval_refuses(kit, state):
    a = kit.action()
    assert ApprovalGuard(kit.config).check(a, _held_ctx(kit, approval=_approval(a, state=state))).verdict == REFUSE


def test_approval_by_a_non_approver_role_does_not_count(kit):
    a = kit.action()
    d = ApprovalGuard(kit.config).check(a, _held_ctx(kit, approval=_approval(a, role="manager")))
    assert d.verdict == REQUIRE_APPROVAL


def test_no_hold_means_no_approval_needed(kit):
    assert ApprovalGuard(kit.config).check(kit.action(), kit.ctx()).verdict == ALLOW


# --- chain ---------------------------------------------------------------------------------

def test_chain_runs_in_config_order(kit):
    assert SafetyChain.from_config(kit.config).names == list(kit.config.guards)


def test_chain_stops_at_first_refusal(kit):
    ctx = kit.ctx(changes=[git(kit, "2026-12-03T01:55:00+06:00")], run_context={"controllers": [ARGO]})
    result = SafetyChain.from_config(kit.config).evaluate(kit.action(), ctx)
    assert result.verdict == REFUSE and result.error_code == "CONTROLLER_CONFLICT"
    assert [d.guard for d in result.decisions] == ["human_recency", "emergency", "self_heal_ownership"]


def test_chain_collects_every_hold_and_approval_clears_them(kit):
    changes = [git(kit, "2026-12-03T01:55:00+06:00", message="EMERGENCY-9: cap")]
    a = kit.action()
    held = SafetyChain.from_config(kit.config).evaluate(a, kit.ctx(changes=changes))
    assert held.verdict == REQUIRE_APPROVAL
    assert {d.guard for d in held.holds} == {"human_recency", "emergency", "autonomy"}
    assert held.error_code == "RECENT_HUMAN_CHANGE"
    ok = SafetyChain.from_config(kit.config).evaluate(a, kit.ctx(changes=changes, approval=_approval(a)))
    assert ok.verdict == ALLOW and ok.approved and ok.error_code is None


def test_unknown_guard_name_fails_loudly_and_new_guards_plug_in(kit, safety_raw):
    from sardar.domain.remediation.model import GateDecision
    from sardar.domain.safety.chain import UnknownGuardError
    from sardar.domain.safety.config import parse_safety_config

    cfg = parse_safety_config({**safety_raw, "guards": ["maintenance_freeze", "approval"]})
    with pytest.raises(UnknownGuardError):
        SafetyChain.from_config(cfg)

    class Freeze:
        name = "maintenance_freeze"

        def __init__(self, config):
            pass

        def check(self, action, ctx):
            return GateDecision(self.name, REQUIRE_APPROVAL, "change freeze", {})

    chain = SafetyChain.from_config(cfg, extra={"maintenance_freeze": Freeze})
    result = chain.evaluate(kit.action(), kit.ctx())
    assert [d.guard for d in result.decisions] == ["maintenance_freeze", "approval"]
    assert result.verdict == REQUIRE_APPROVAL
