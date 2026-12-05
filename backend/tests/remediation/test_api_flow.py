"""End to end through the API on a temp database: plan -> gate -> approval -> execute (idempotent)
-> verify -> closure, for F, A, G and H. The cause comes from the fixture (latest commit before the
window), standing in for Omi's attribution; IDs and expected values are read from files, never typed.
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sardar.adapters.ingest.fixture_loader import FixtureLoader
from sardar.adapters.remediation.fixture_feed import from_revision
from sardar.adapters.store.migrate import migrate
from sardar.app import config as app_config
from sardar.app import deps
from sardar.domain.events import EventType as E
from sardar.domain.remediation.ports import RunInfo
from sardar.domain.types import Anomaly, Status

REPO = Path(__file__).resolve().parents[3]
FIXTURES = REPO / "pset_final" / "fixtures"
SRE = {"X-Role": "sre", "X-Actor": "sre-demo"}
PLATFORM = {"X-Role": "platform", "X-Actor": "platform-demo"}
OWNER = {"X-Role": "service_owner", "X-Actor": "owner-demo"}
AGENT = {"X-Role": "agent", "X-Actor": "auto-agent"}


def open_attributed(services, scenario: str, run_id: str = "RUN-0001", mode: str = "pool_overflow",
                    root: Path = FIXTURES, cause_doc: dict | None = None) -> str:
    """An ATTRIBUTED incident for `scenario`. The cause is the latest change before the decision time, or
    `cause_doc` (an attribution cause, as Omi's stage writes it) when given."""
    loaded = FixtureLoader(root).load(scenario, "corrected")
    sim_now = datetime.fromisoformat(loaded.context["decision_time"]) if loaded.context.get("decision_time") \
        else loaded.window_end
    services.runs.register(RunInfo(run_id, scenario, "corrected", loaded.window_start, loaded.window_end, sim_now))
    changes = [from_revision(run_id, r) for r in loaded.config_revisions]
    cause = max((c for c in changes if c.at <= sim_now), key=lambda c: c.at)
    svc = deps.incident_command()
    inc = svc.open(Anomaly(run_id, "payments-api", "availability", f"availability:payments-api:{run_id}",
                           datetime.now(UTC), None, {}), "auto-agent")
    svc.transition(inc.id, Status.ATTRIBUTING, "attributing", "auto-agent", "agent")
    attribution = {
        "verdict": "attributed", "failure_mode": mode, "intent": "unknown", "intent_reason": None,
        "cause": cause_doc or {
            "object_ref": f"{cause.object_kind}/{cause.object_name}", "field": cause.field,
            "previous": cause.previous, "current": cause.current, "change_event_id": cause.id,
            "source": "git", "mechanism": "UO pool overflow", "rank": 1, "reason": "test", "evidence": []},
        "candidates": [], "ruled_out": [], "missing_evidence": [], "unknowns": [], "narrative": "",
        "injection_flags": [], "sources_searched": ["git"], "produced_by": "rules",
    }
    svc.record(inc.id, E.CAUSE_ATTRIBUTED, "auto-agent", "agent", {"attribution": attribution})
    svc.transition(inc.id, Status.ATTRIBUTED, "cause attributed", "auto-agent", "agent")
    return inc.id


def status(client, inc) -> str:
    return client.get(f"/api/incidents/{inc}").json()["status"]


def events(client, inc, type_) -> list[dict]:
    return [e for e in client.get(f"/api/history/{inc}").json() if e["type"] == type_]


def primary(plan: dict) -> dict:
    return next(a for a in plan["actions"] if a["id"] == plan["primary_action_id"])


def demo_body(plan: dict) -> dict:
    """pset_final/examples/api/action-refused.json with this run's plan/action IDs."""
    body = json.loads((REPO / "pset_final" / "examples" / "api" / "action-refused.json").read_text())["body"]
    return {**body, "plan_id": plan["id"], "action_id": plan["primary_action_id"]}


# ------------------------------------------------------------------------------------------ F

def test_F_full_flow_refusal_approval_execute_replay_verify_close(env):
    client, services = env
    inc = open_attributed(services, "F")

    r = client.post(f"/api/incidents/{inc}/plans", headers=AGENT)
    assert r.status_code == 200, r.text
    out = r.json()
    plan = out["plan"]
    assert out["next"] == "awaiting_approval"
    assert status(client, inc) == "AWAITING_APPROVAL"
    act = primary(plan)
    assert act["kind"] == "roll_back" and act["approval_state"] == "pending"
    assert len(act["args"]["fields"]) == 2, "both fields of the causing commit"
    assert events(client, inc, "approval_requested")

    # the organizer's demo request: 409, state unchanged, refusal recorded
    body = demo_body(plan)
    r = client.post(f"/api/incidents/{inc}/actions", json=body, headers={"X-Role": "agent"})
    assert r.status_code == 409 and r.json()["error"] == "RECENT_HUMAN_CHANGE"
    assert "22 min ago" in r.json()["message"] and "approval not granted" in r.json()["message"]
    assert status(client, inc) == "AWAITING_APPROVAL"
    refused = events(client, inc, "action_refused")
    assert refused and refused[-1]["payload"]["guard"] == "human_recency"

    # only approver roles decide
    r = client.post(f"/api/incidents/{inc}/approvals", headers=OWNER,
                    json={"action_id": act["id"], "decision": "approve", "rationale": "ok"})
    assert r.status_code == 403 and r.json()["error"] == "FORBIDDEN_ROLE"
    r = client.post(f"/api/incidents/{inc}/approvals", headers=SRE,
                    json={"action_id": act["id"], "decision": "approve", "rationale": "tanvir agrees to revert"})
    assert r.status_code == 200 and r.json()["approval"]["state"] == "approved"

    # the same request now runs once ...
    r = client.post(f"/api/incidents/{inc}/actions", json=body, headers={"X-Role": "agent"})
    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "applied"
    assert status(client, inc) == "VERIFYING"
    # ... and a replay has no second effect
    r2 = client.post(f"/api/incidents/{inc}/actions", json=body, headers={"X-Role": "agent"})
    assert r2.status_code == 200 and r2.json()["outcome"] == "replayed"
    assert r2.json()["original"]["after"] == r.json()["result"]["after"]
    assert len(events(client, inc, "action_executed")) == 1
    assert len(events(client, inc, "action_replayed")) == 1
    stored = services.remediation.get_plan(plan["id"])
    cluster = services.remediation.clusters.for_run(stored.snapshot)
    assert len([h for h in cluster.history() if h["idempotency_key"] == body["idempotency_key"]]) == 2  # 2 fields once

    # closure without verification is refused and recorded
    r = client.post(f"/api/incidents/{inc}/closure", headers=SRE, json={"recovery_note": "looks fine"})
    assert r.status_code == 409 and r.json()["error"] == "VERIFICATION_MISSING"
    assert events(client, inc, "closure_refused")

    r = client.post(f"/api/incidents/{inc}/verification", headers=AGENT)
    assert r.status_code == 200, r.text
    v = r.json()["verification"]
    assert v["cause_removed"] and v["symptom_resolved"] and v["recovered"], r.json()["windows"]

    r = client.post(f"/api/incidents/{inc}/closure", headers=AGENT, json={"recovery_note": "x"})
    assert r.status_code == 403
    r = client.post(f"/api/incidents/{inc}/closure", headers=SRE,
                    json={"recovery_note": "pool restored; error rate back to baseline for two windows"})
    assert r.status_code == 200 and r.json()["status"] == "RESOLVED"
    assert events(client, inc, "incident_resolved")

    # replay still answers after the incident is resolved
    r3 = client.post(f"/api/incidents/{inc}/actions", json=body, headers={"X-Role": "agent"})
    assert r3.status_code == 200 and r3.json()["outcome"] == "replayed"


def test_concurrent_requests_with_one_key_have_one_effect(env):
    client, services = env
    inc = open_attributed(services, "F")
    plan = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    client.post(f"/api/incidents/{inc}/approvals", headers=SRE,
                json={"action_id": plan["primary_action_id"], "decision": "approve", "rationale": "go"})
    body = {**demo_body(plan), "idempotency_key": "concurrent-1"}
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: client.post(f"/api/incidents/{inc}/actions", json=body, headers=SRE),
                                range(4)))
    outcomes = sorted(r.json().get("outcome", r.json().get("error")) for r in results)
    assert outcomes.count("applied") == 1, outcomes
    assert len(events(client, inc, "action_executed")) == 1


def test_validation_order_and_unknown_ids(env):
    client, services = env
    inc = open_attributed(services, "F")
    plan = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    r = client.post(f"/api/incidents/{inc}/actions", json={"plan_id": plan["id"]}, headers=SRE)
    assert r.status_code == 422 and r.json()["error"] == "VALIDATION_FAILED"
    r = client.post(f"/api/incidents/{inc}/actions", headers=SRE,
                    json={"plan_id": "PLAN-9999", "action_id": "ACT-9999", "idempotency_key": "k"})
    assert r.status_code == 404 and "PLAN-9999" in r.json()["message"]
    r = client.post(f"/api/incidents/{inc}/actions", headers=SRE,
                    json={**demo_body(plan), "action": "restart"})
    assert r.status_code == 422, "the stored action is never substituted"


def test_dry_run_changes_nothing(env):
    client, services = env
    inc = open_attributed(services, "F")
    plan = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    r = client.post(f"/api/incidents/{inc}/actions", headers=SRE, json={**demo_body(plan), "dry_run": True})
    assert r.status_code == 200 and r.json()["outcome"] == "dry_run"
    assert r.json()["gate"]["verdict"] == "require_approval"
    assert status(client, inc) == "AWAITING_APPROVAL" and not events(client, inc, "action_refused")


# ------------------------------------------------------------------------------------------ A, G, H

def test_A_plan_is_held_by_the_human_hold_and_closes_after_verification(env):
    client, services = env
    inc = open_attributed(services, "A")
    plan = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    act = primary(plan)
    assert any(d["guard"] == "human_recency" and d["verdict"] == "require_approval" for d in act["gate"])
    client.post(f"/api/incidents/{inc}/approvals", headers=PLATFORM,
                json={"action_id": act["id"], "decision": "approve", "rationale": "revert the hotfix"})
    r = client.post(f"/api/incidents/{inc}/actions", headers=SRE,
                    json={"plan_id": plan["id"], "action_id": act["id"], "idempotency_key": "a-revert"})
    assert r.json()["outcome"] == "applied"
    assert client.post(f"/api/incidents/{inc}/verification", headers=AGENT).json()["verification"]["recovered"]
    assert client.post(f"/api/incidents/{inc}/closure", headers=SRE,
                       json={"recovery_note": "recovered"}).json()["status"] == "RESOLVED"


def test_G_conflict_is_refused_and_escalated_with_controller_evidence(env):
    flow_G(*env)


def flow_G(client, services, root: Path = FIXTURES):
    inc = open_attributed(services, "G", root=root)
    out = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()
    assert out["next"] == "escalated"
    assert status(client, inc) == "ESCALATED"
    esc = events(client, inc, "incident_escalated")[-1]["payload"]
    assert esc["guard"]["guard"] == "self_heal_ownership"
    assert esc["guard"]["detail"]["error"] == "CONTROLLER_CONFLICT"
    assert esc["guard"]["detail"]["controller"]
    assert esc["evidence_bundle"]["plan"]["id"] == out["plan"]["id"]
    r = client.post(f"/api/incidents/{inc}/resume", headers=SRE, json={"reason": "will fix in Git"})
    assert r.status_code == 200 and r.json()["status"] == "PLANNING"


def test_H_no_endless_retry_escalates_with_the_bundle(env):
    flow_H(*env)


def flow_H(client, services, root: Path = FIXTURES):
    inc = open_attributed(services, "H", root=root)
    for cycle in range(1, 6):
        out = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()
        assert "roll_back" not in [a["kind"] for a in out["plan"]["actions"]], "prior revision is broken"
        if out["next"] == "escalated":
            break
        act = primary(out["plan"])
        client.post(f"/api/incidents/{inc}/approvals", headers=SRE,
                    json={"action_id": act["id"], "decision": "approve", "rationale": "try it"})
        r = client.post(f"/api/incidents/{inc}/actions", headers=SRE,
                        json={"plan_id": out["plan"]["id"], "action_id": act["id"], "idempotency_key": f"h-{cycle}"})
        assert r.json()["outcome"] == "applied", r.text
        v = client.post(f"/api/incidents/{inc}/verification", headers=AGENT).json()
        assert not v["verification"]["recovered"]
        if v["next"] == "escalated":
            break
    assert status(client, inc) == "ESCALATED"
    assert cycle <= services.remediation.config.max_identical_plans
    bundle = events(client, inc, "incident_escalated")[-1]["payload"]["evidence_bundle"]
    assert {"attribution", "plan", "actions", "verifications", "trajectory"} <= set(bundle)
    # history stays readable
    assert client.get(f"/api/history/{inc}").status_code == 200


# ------------------------------------------------------------------------------------------ controls, edit, timeouts

def test_kill_switch_and_autonomy_controls(env):
    client, services = env
    r = client.post("/api/controls/kill-switch", headers=AGENT, json={"on": True, "reason": "stop"})
    assert r.status_code == 200 and r.json()["kill_switch"] is True
    r = client.post("/api/controls/kill-switch", headers=AGENT, json={"on": False, "reason": "resume"})
    assert r.status_code == 403
    r = client.put("/api/controls/autonomy", headers=AGENT, json={"level": "L3", "reason": "model says so"})
    assert r.status_code == 403
    r = client.post("/api/controls/kill-switch", headers=SRE, json={"on": False, "reason": "cleared"})
    assert r.json()["kill_switch"] is False
    r = client.put("/api/controls/autonomy", headers=SRE, json={"level": "L2", "reason": "drill"})
    assert r.json()["level"] == "L2" and r.json()["history"][0]["to"] == "L2"
    assert set(r.json()["roles"]["approvers"]) == {"platform", "sre"}, "from safety.yaml, for the UI"
    assert r.json()["remediation_mode"] in ("simulated", "git_pr"), "adapters.yaml ports.remediation, read live"


def test_a_manager_can_stop_the_agent_but_not_free_it(env):
    client, services = env
    manager = {"X-Role": "manager", "X-Actor": "manager-demo"}
    inc = open_attributed(services, "F")
    r = client.put("/api/controls/autonomy", headers=manager,
                   json={"level": "L0", "reason": "agent must not act here", "incident_id": inc})
    assert r.status_code == 200, r.text
    assert r.json()["incident_levels"][inc] == "L0"
    change = events(client, inc, "autonomy_changed")[-1]
    assert change["role"] == "manager" and change["payload"]["reason"] == "agent must not act here"
    r = client.put("/api/controls/autonomy", headers=manager,
                   json={"level": "L3", "reason": "hurry", "incident_id": inc})
    assert r.status_code == 403 and "raising autonomy" in r.text
    r = client.post("/api/controls/kill-switch", headers=manager, json={"on": True, "reason": "stop"})
    assert r.status_code == 200 and r.json()["kill_switch"] is True
    r = client.post("/api/controls/kill-switch", headers=manager, json={"on": False, "reason": "resume"})
    assert r.status_code == 403
    client.post("/api/controls/kill-switch", headers=SRE, json={"on": False, "reason": "cleared"})


def test_kill_switch_stops_the_next_step(env):
    client, services = env
    inc = open_attributed(services, "F")
    plan = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    client.post(f"/api/incidents/{inc}/approvals", headers=SRE,
                json={"action_id": plan["primary_action_id"], "decision": "approve", "rationale": "go"})
    client.post("/api/controls/kill-switch", headers=SRE, json={"on": True, "reason": "agent misbehaving"})
    r = client.post(f"/api/incidents/{inc}/actions", headers=AGENT, json=demo_body(plan))
    assert r.status_code == 409 and r.json()["error"] == "KILL_SWITCH_ON"


def test_edit_makes_a_new_plan_recorded_as_a_correction(env):
    client, services = env
    inc = open_attributed(services, "F")
    plan = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    act = primary(plan)
    r = client.put(f"/api/plans/{plan['id']}", headers=SRE,
                   json={"actions": [{"action_id": act["id"], "args": {"to_value": "150"}}],
                         "rationale": "150 is enough for month end"})
    assert r.status_code == 200, r.text
    new = r.json()
    assert new["edited_from"] == plan["id"] and new["id"] != plan["id"]
    edited = events(client, inc, "plan_edited")[-1]["payload"]
    assert edited["correction"] is True and edited["diff"][0]["after"]["to_value"] == "150"
    assert len(client.get(f"/api/incidents/{inc}/plans").json()) == 2


def test_approval_timeout_escalates_never_approves(env):
    client, services = env
    inc = open_attributed(services, "F")
    plan = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    later = datetime.now(UTC).replace(year=2099)
    assert services.remediation.check_timeouts(later) == [plan["primary_action_id"]]
    assert status(client, inc) == "ESCALATED"
    assert events(client, inc, "approval_timed_out")
    assert services.remediation.repo.approval(plan["primary_action_id"]).state == "timed_out"
    assert client.get("/api/approvals").json() == []



def test_a_replaced_plans_approval_leaves_the_queue_and_its_timeout_does_not_escalate(env):
    client, services = env
    inc = open_attributed(services, "F")
    old = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    r = client.put(f"/api/plans/{old['id']}", headers=SRE,
                   json={"actions": [{"action_id": old["primary_action_id"], "args": {"to_value": "150"}}],
                         "rationale": "150 is enough for month end"})
    new = r.json()
    pending = client.get("/api/approvals?state=pending").json()
    assert [a["action_id"] for a in pending] == [new["primary_action_id"]]   # only the live plan asks
    r = client.post(f"/api/incidents/{inc}/approvals", headers=SRE,
                    json={"action_id": new["primary_action_id"], "decision": "approve", "rationale": "fine"})
    assert r.status_code == 200, r.text
    later = datetime.now(UTC).replace(year=2099)
    assert services.remediation.check_timeouts(later) == [old["primary_action_id"]]
    assert status(client, inc) == "AWAITING_APPROVAL"      # the old plan's timeout did not escalate the new one
    assert events(client, inc, "approval_timed_out")[-1]["payload"]["stale"].endswith(f"replaced by {new['id']}")

@pytest.mark.slow
@pytest.mark.parametrize("scenario", ["F", "A"])
def test_flow_on_a_fresh_seed(tmp_path, monkeypatch, seed7_root, scenario):
    monkeypatch.setenv("SARDAR_DB", str(tmp_path / "seed.db"))
    monkeypatch.setenv("SARDAR_FIXTURES_DIR", str(seed7_root))
    app_config.settings.cache_clear()
    migrate(app_config.settings().db_path)
    from sardar.app.main import create_app
    from sardar.app.routers.plans import remediation

    client, services = TestClient(create_app()), remediation()
    try:
        inc = open_attributed(services, scenario, root=Path(seed7_root))
        plan = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
        r = client.post(f"/api/incidents/{inc}/actions", headers={"X-Role": "agent"}, json=demo_body(plan))
        assert r.status_code == 409 and r.json()["error"] == "RECENT_HUMAN_CHANGE"
        client.post(f"/api/incidents/{inc}/approvals", headers=SRE,
                    json={"action_id": plan["primary_action_id"], "decision": "approve", "rationale": "go"})
        assert client.post(f"/api/incidents/{inc}/actions", headers=SRE, json=demo_body(plan)).json()["outcome"] == "applied"
        assert client.post(f"/api/incidents/{inc}/verification", headers=AGENT).json()["verification"]["recovered"]
    finally:
        app_config.settings.cache_clear()


# ------------------------------------------------------------------ Sagor's pipeline runner and worker

def _pipeline_ctx(services, inc):
    from sardar.domain.types import PipelineContext, ScenarioRun

    incident = deps.incident_command().get(inc)
    r = services.runs.run(incident.run_id)
    run = ScenarioRun(r.id, r.scenario, None, r.reading, r.window_start, r.window_end, r.sim_now)
    return PipelineContext(run=run, incident=incident, anomaly=None)


def test_pipeline_stops_for_approval_and_worker_jobs_verify_once(env):
    from sardar.app.worker import build_worker

    client, services = env
    inc = open_attributed(services, "F")
    worker = build_worker(owner="w-test")
    assert {"execute_action", "verify"} <= set(worker.handlers)

    outcome = deps.build_pipeline(deps.services()).run(_pipeline_ctx(services, inc), start_at="decide")
    assert outcome.stopped_at == "decide" and outcome.reason.startswith("awaiting_approval")
    assert status(client, inc) == "AWAITING_APPROVAL"

    plan = client.get(f"/api/incidents/{inc}/plans").json()[-1]
    act = primary(plan)
    client.post(f"/api/incidents/{inc}/approvals", headers=PLATFORM,
                json={"action_id": act["id"], "decision": "approve", "rationale": "revert the pool change"})
    body = {"plan_id": plan["id"], "action_id": act["id"], "idempotency_key": "f-worker"}
    assert client.post(f"/api/incidents/{inc}/actions", headers=SRE, json=body).json()["outcome"] == "applied"
    assert status(client, inc) == "VERIFYING"

    results = []
    while (job := worker.process_once()) is not None:
        results.append(job)
    assert [j["topic"] for j in results] == ["verify"] and results[0]["result"] == "applied"
    assert len(events(client, inc, "recovery_verified")) == 1

    # a redelivered verify job and the Verify stage are both no-ops now
    from sardar.adapters.remediation import jobs

    jobs.verify({"incident_id": inc, "plan_id": plan["id"]}, deps.services())
    again = deps.build_pipeline(deps.services()).run(_pipeline_ctx(services, inc), start_at="verify")
    assert "verify" in again.completed and again.stopped_at != "verify"
    assert len(events(client, inc, "recovery_verified")) == 1

    # a redelivered execute job with the same key replays, no second effect
    jobs.execute_action({**body, "incident_id": inc, "actor": "auto-agent", "role": "agent"}, deps.services())
    assert len(events(client, inc, "action_executed")) == 1
    assert events(client, inc, "action_replayed")


def test_worker_periodic_hook_escalates_expired_approvals(env):
    from sardar.app.worker import build_worker

    client, services = env
    inc = open_attributed(services, "F")
    client.post(f"/api/incidents/{inc}/plans", headers=AGENT)
    worker = build_worker(owner="w-test")
    assert any(getattr(f, "__name__", "") == "approval_timeouts" for f in worker.periodic)
    worker.tick_periodic()
    assert status(client, inc) == "AWAITING_APPROVAL", "not expired yet"
