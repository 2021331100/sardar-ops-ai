"""Recovery ladder: order, safety classification, failure-mode rules, declined causes."""
from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

from sardar.domain.remediation.ladder import build_plan
from sardar.domain.remediation.model import Autonomy, IdempotencyClass, LadderLevel

NOW = datetime.fromisoformat("2026-12-03T02:05:00+06:00")
FIELD = "trafficPolicy.connectionPool.tcp.maxConnections"


def cause(previous="200", current="20", **kw):
    return SimpleNamespace(object_ref="DestinationRule/ledger-service", field=FIELD, previous=previous,
                           current=current, change_event_id="CHG-X", **kw)


def attribution(mode="pool_overflow", verdict="attributed", c=None, **kw):
    return SimpleNamespace(verdict=verdict, cause=c if c is not None or verdict != "attributed" else cause(),
                           failure_mode=mode, intent="mistake", candidates=kw.get("candidates", []),
                           missing_evidence=kw.get("missing_evidence", []))


def impact(scope="service", routes=(("/v1/payments", 30000, 4260), ("/v1/payments/payout", 50, 1)), pods=()):
    return SimpleNamespace(service="payments-api", scope=scope, affected_pods=tuple(pods),
                           affected_routes=tuple(SimpleNamespace(route=r, total=t, bad=b) for r, t, b in routes))


def plan(config, attr, imp=None, **kw):
    return build_plan(attr, imp or impact(), config, plan_id="PLAN-0001", incident_id="INC-0001",
                      created_at=NOW, **kw)


def test_pool_overflow_plan_is_ordered_and_never_restarts_or_scales(config):
    result = plan(config, attribution())
    kinds = [a.kind for a in result.plan.actions]
    levels = [a.ladder_level for a in result.plan.actions]
    assert levels == sorted(levels), "least to most invasive"
    assert kinds[-1] == "escalate"
    assert not any("restart" in k or "scale" in k for k in kinds)
    assert kinds[0] not in ("restart", "scale")
    assert "restart" in result.excluded[0]["kinds"] and "pool" in result.excluded[0]["reason"]
    assert "retry_with_backoff" in {s.kind for s in result.skipped}, "retries feed an overflowing pool"


def test_every_action_carries_its_safety_classification(config):
    for a in plan(config, attribution()).plan.actions:
        assert isinstance(a.idempotency_class, IdempotencyClass)
        assert isinstance(a.reversible, bool) and a.reversibility_note
        assert a.blast_radius and isinstance(a.required_autonomy, Autonomy)
        assert a.approval_state == "not_required" and a.gate == []


def test_roll_back_is_field_level_with_undo(config):
    rb = next(a for a in plan(config, attribution()).plan.actions if a.kind == "roll_back")
    assert rb.ladder_level == LadderLevel.ROLL_BACK
    assert rb.target == "DestinationRule/ledger-service"
    assert rb.args["field"] == FIELD and rb.args["to_value"] == "200" and rb.args["from_value"] == "20"
    assert rb.undo["kind"] == "roll_back" and rb.undo["to_value"] == "20"
    assert rb.undo["fields"] == [{"field": FIELD, "from_value": "200", "to_value": "20"}]
    assert rb.required_autonomy == config.per_action["roll_back"]


def test_roll_back_covers_every_field_of_the_causing_commit_only(config):
    pending = "trafficPolicy.connectionPool.http.http1MaxPendingRequests"
    companions = [{"field": pending, "previous": "1024", "current": "10"}]
    rb = next(a for a in plan(config, attribution(), companion_fields=companions).plan.actions
              if a.kind == "roll_back")
    assert [f["field"] for f in rb.args["fields"]] == [FIELD, pending]
    assert rb.args["fields"][1] == {"field": pending, "from_value": "10", "to_value": "1024"}


def test_a_broken_companion_value_blocks_the_roll_back(config):
    companions = [{"field": "trafficPolicy.connectionPool.http.http1MaxPendingRequests", "previous": "0", "current": "10"}]
    result = plan(config, attribution(), companion_fields=companions)
    assert "roll_back" not in [a.kind for a in result.plan.actions]


def test_circuit_break_targets_the_worst_route_and_uses_the_single_route_level(config):
    cb = next(a for a in plan(config, attribution()).plan.actions if a.kind == "circuit_break")
    assert cb.args == {"service": "payments-api", "route": "/v1/payments", "scope": "single_route"}
    assert cb.blast_radius == "single_route"
    assert cb.required_autonomy == config.per_action["circuit_break_single_route"]


def test_declined_cause_gives_only_a_hand_off(config):
    result = plan(config, attribution(verdict="declined", missing_evidence=["span for /v1/payments"]))
    assert [a.kind for a in result.plan.actions] == ["escalate"]
    assert result.plan.actions[0].args["missing_evidence"] == ["span for /v1/payments"]


def test_needs_choice_asks_the_operator_then_escalates(config):
    cands = [SimpleNamespace(object_ref="DestinationRule/ledger-service"), SimpleNamespace(object_ref="VirtualService/x")]
    result = plan(config, attribution(verdict="needs_choice", candidates=cands))
    assert [a.kind for a in result.plan.actions] == ["ask_operator", "escalate"]
    assert result.plan.actions[0].args["options"] == ["DestinationRule/ledger-service", "VirtualService/x"]


def test_broken_previous_revision_is_not_rolled_back_to(config):
    result = plan(config, attribution(c=cause(previous="0")))
    assert "roll_back" not in [a.kind for a in result.plan.actions]
    reason = next(s.reason for s in result.skipped if s.kind == "roll_back")
    assert "previous revision is broken too" in reason


def test_an_attempt_already_made_is_not_repeated(config):
    attempt = {"at": "2026-12-03T02:02:00+06:00", "action": "roll_back",
               "target": "DestinationRule/ledger-service", "applied_value": "200", "note": "did not help"}
    result = plan(config, attribution(), previous_attempts=[attempt])
    assert "roll_back" not in [a.kind for a in result.plan.actions]
    reason = next(s.reason for s in result.skipped if s.kind == "roll_back")
    assert "already tried: did not help" in reason
    assert attempt["at"] not in reason, "the note says when; a bare ISO time next to it reads as a second time"
    bare = plan(config, attribution(), previous_attempts=[{k: v for k, v in attempt.items() if k != "note"}])
    assert f"already tried at {attempt['at']}" in next(s.reason for s in bare.skipped if s.kind == "roll_back")


def test_quarantine_only_for_a_subset_or_one_replica(config):
    service_wide = plan(config, attribution())
    assert "quarantine" not in [a.kind for a in service_wide.plan.actions]
    one_pod = plan(config, attribution(), impact(scope="replica", pods=["payments-api-7d9f8c6b5-x4k2p"]))
    q = next(a for a in one_pod.plan.actions if a.kind == "quarantine")
    assert q.target == "pod:payments-api-7d9f8c6b5-x4k2p" and q.blast_radius == "single_pod"


def test_unknown_failure_mode_uses_default_rungs(config):
    result = plan(config, attribution(mode="something_new"))
    assert [a.kind for a in result.plan.actions] == [*config.default_rungs, "escalate"]


def test_required_level_follows_an_operator_override(config):
    from sardar.domain.remediation.policy import AutonomyPolicy
    policy = AutonomyPolicy(config)
    policy.set_action_level("roll_back", "L1", actor="platform-demo", role="platform", reason="drill")
    rb = next(a for a in plan(config, attribution(), required_for=policy.required_for).plan.actions
              if a.kind == "roll_back")
    assert rb.required_autonomy == Autonomy.L1
