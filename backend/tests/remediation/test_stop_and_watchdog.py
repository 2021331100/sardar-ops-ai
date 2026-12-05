"""Stop (and roll back) a running or stuck remediation, the stuck-step watchdog, and the guards around them.

POST /incidents/{id}/stop {reason, roll_back}: ESCALATED first, pending approvals closed, an unmerged revert PR
closed; with roll_back every step still in effect is undone (newest first) from the cluster history, and a
merged revert PR is reverted in Git. Resume + a new plan is the restart. The watchdog escalates an incident left
in EXECUTING / VERIFYING past safety.yaml limits and never undoes anything itself.
Values and IDs are read from the fixtures and the plan, never typed in.
"""
from __future__ import annotations

from datetime import timedelta

from test_api_flow import AGENT, PLATFORM, SRE, events, open_attributed, primary, status
from test_saga import _mode, git, open_variant, repo_root, saga_of, steps

from sardar.adapters.remediation import jobs
from sardar.app import deps

OWNER = {"X-Role": "service_owner", "X-Actor": "owner-demo"}


def _executed_F(client, services, key: str = "f-stop"):
    """F: plan, approve, execute the field-level roll back -> VERIFYING (no worker runs the verify job)."""
    inc = open_attributed(services, "F")
    plan = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    act = primary(plan)
    client.post(f"/api/incidents/{inc}/approvals", headers=SRE,
                json={"action_id": act["id"], "decision": "approve", "rationale": "revert it"})
    r = client.post(f"/api/incidents/{inc}/actions", headers=SRE,
                    json={"plan_id": plan["id"], "action_id": act["id"], "idempotency_key": key})
    assert r.status_code == 200 and r.json()["outcome"] == "applied", r.text
    assert status(client, inc) == "VERIFYING"
    return inc, plan, act


def _live(services, plan, act) -> dict:
    stored = services.remediation.get_plan(plan["id"])
    cluster = services.remediation.clusters.for_run(stored.snapshot)
    return {f["field"]: cluster.current(act["args"]["object_ref"], f["field"]) for f in act["args"]["fields"]}


# ------------------------------------------------------------------ stop and roll back

def test_stop_and_roll_back_puts_every_field_back_and_resume_restarts(env):
    client, services = env
    inc, plan, act = _executed_F(client, services)
    fields = act["args"]["fields"]
    assert _live(services, plan, act) == {f["field"]: f["to_value"] for f in fields}

    r = client.post(f"/api/incidents/{inc}/stop", headers=SRE, json={"reason": "wrong fix", "roll_back": True})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["incident"]["status"] == "ESCALATED"
    assert [u["action_id"] for u in out["undone"]] == [act["id"]] and out["undo_failed"] == []
    # every field of the step is back at what the apply found
    assert _live(services, plan, act) == {f["field"]: f["from_value"] for f in fields}

    esc = events(client, inc, "incident_escalated")[-1]["payload"]
    assert esc["stopped"]["roll_back"] is True and esc["stopped"]["from_status"] == "VERIFYING"
    comp = events(client, inc, "saga_compensated")[-1]["payload"]
    assert comp["direct"] is True and comp["action_id"] == act["id"] and comp["compensations"][0]["ok"] is True
    key = services.remediation.repo.get_key("f-stop")
    assert key.result["undone"]["by"] == "sre-demo"
    # history keeps the original step: nothing deleted
    assert len(events(client, inc, "action_executed")) == 1

    # the queued verify job is a no-op now (the incident is not VERIFYING)
    jobs.verify({"incident_id": inc, "plan_id": plan["id"]}, deps.services())
    assert not events(client, inc, "recovery_verified") and not events(client, inc, "verification_failed")

    # rolling back twice has nothing left to do
    r = client.post(f"/api/incidents/{inc}/stop", headers=SRE, json={"reason": "again", "roll_back": True})
    assert r.status_code == 422 and "nothing to roll back" in r.json()["message"]

    # restart: resume -> PLANNING -> a new plan offers the same roll back again (it was abandoned, not failed)
    r = client.post(f"/api/incidents/{inc}/resume", headers=SRE, json={"reason": "try again with care"})
    assert r.status_code == 200 and status(client, inc) == "PLANNING"
    again = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    assert again["id"] != plan["id"] and primary(again)["kind"] == "roll_back"


def test_stop_without_roll_back_leaves_the_fix_and_closes_the_pending_approval(env):
    client, services = env
    inc = open_attributed(services, "F")
    plan = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    assert status(client, inc) == "AWAITING_APPROVAL"
    assert client.get("/api/approvals?state=pending").json()

    r = client.post(f"/api/incidents/{inc}/stop", headers=OWNER, json={"reason": "hold on"})
    assert r.status_code == 200, r.text
    assert r.json()["approvals_closed"] == [plan["primary_action_id"]]
    assert status(client, inc) == "ESCALATED"
    assert client.get("/api/approvals?state=pending").json() == []
    assert events(client, inc, "approval_rejected")[-1]["payload"]["stopped"] is True
    # its timeout no longer fires
    assert services.remediation.check_timeouts(services.remediation.clock.now() + timedelta(days=1)) == []

    # stopping an already stopped incident without roll back is refused, with what to do instead
    r = client.post(f"/api/incidents/{inc}/stop", headers=SRE, json={"reason": "again"})
    assert r.status_code == 422 and "already stopped" in r.json()["message"]


def test_who_may_stop_and_roll_back(env):
    client, services = env
    inc, plan, act = _executed_F(client, services)
    r = client.post(f"/api/incidents/{inc}/stop", headers=AGENT, json={"reason": "x"})
    assert r.status_code == 403 and r.json()["error"] == "FORBIDDEN_ROLE"
    r = client.post(f"/api/incidents/{inc}/stop", headers=OWNER, json={"reason": "x", "roll_back": True})
    assert r.status_code == 403 and "roll back" in r.json()["message"]
    r = client.post(f"/api/incidents/{inc}/stop", headers=SRE, json={"reason": "   "})
    assert r.status_code == 422
    assert status(client, inc) == "VERIFYING", "a refused stop changes nothing"


def test_kill_switch_blocks_the_roll_back_but_not_the_stop(env):
    client, services = env
    inc, plan, act = _executed_F(client, services)
    client.post("/api/controls/kill-switch", headers=SRE, json={"on": True, "reason": "freeze"})
    r = client.post(f"/api/incidents/{inc}/stop", headers=SRE, json={"reason": "undo", "roll_back": True})
    assert r.status_code == 409 and r.json()["error"] == "KILL_SWITCH_ON"
    assert status(client, inc) == "VERIFYING"
    r = client.post(f"/api/incidents/{inc}/stop", headers=SRE, json={"reason": "stop only"})
    assert r.status_code == 200 and status(client, inc) == "ESCALATED"
    assert _live(services, plan, act) == {f["field"]: f["to_value"] for f in act["args"]["fields"]}
    # with the switch off again, the escalated incident can still be rolled back
    client.post("/api/controls/kill-switch", headers=SRE, json={"on": False, "reason": "clear"})
    r = client.post(f"/api/incidents/{inc}/stop", headers=SRE, json={"reason": "now undo", "roll_back": True})
    assert r.status_code == 200 and r.json()["undone"]
    assert _live(services, plan, act) == {f["field"]: f["from_value"] for f in act["args"]["fields"]}


def test_a_field_changed_since_is_not_overwritten(env):
    client, services = env
    inc, plan, act = _executed_F(client, services)
    stored = services.remediation.get_plan(plan["id"])
    cluster = services.remediation.clusters.for_run(stored.snapshot)
    first = act["args"]["fields"][0]
    cluster.write_from_git(act["args"]["object_ref"], {first["field"]: "999"}, "manual", "someone")
    r = client.post(f"/api/incidents/{inc}/stop", headers=SRE, json={"reason": "undo", "roll_back": True})
    assert r.status_code == 200
    out = r.json()
    assert out["undone"] == [] and "changed it since" in out["undo_failed"][0]["message"]
    assert cluster.current(act["args"]["object_ref"], first["field"]) == "999"
    assert events(client, inc, "saga_compensated")[-1]["payload"]["compensations"][0]["ok"] is False


def test_cluster_undo_with_one_key_is_one_effect(env):
    client, services = env
    inc, plan, act = _executed_F(client, services)
    stored = services.remediation.get_plan(plan["id"])
    action = next(a for a in stored.plan.actions if a.id == act["id"])
    cluster = services.remediation.clusters.for_run(stored.snapshot)
    first = cluster.undo(action, "undo-k1")
    second = cluster.undo(action, "undo-k1")
    assert first.outcome == "applied" and "no second effect" in second.message
    assert len([h for h in cluster.history() if h["idempotency_key"] == "undo-k1"]) == len(act["args"]["fields"])


# ------------------------------------------------------------------ stale automatic job

def test_a_queued_automatic_step_does_not_run_after_a_stop_and_restart(env):
    client, services = env
    inc = open_attributed(services, "F")
    plan = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    client.post(f"/api/incidents/{inc}/stop", headers=SRE, json={"reason": "stop"})
    client.post(f"/api/incidents/{inc}/resume", headers=SRE, json={"reason": "replan"})
    assert status(client, inc) == "PLANNING"
    out = services.remediation.handle_execute_job({
        "incident_id": inc, "plan_id": plan["id"], "action_id": plan["primary_action_id"],
        "idempotency_key": f"auto-{plan['id']}-{plan['primary_action_id']}"})
    assert out["outcome"] == "skipped" and "stopped or escalated after" in out["reason"]
    assert status(client, inc) == "PLANNING" and not events(client, inc, "action_executed")


# ------------------------------------------------------------------ watchdog

def test_watchdog_escalates_a_step_stuck_in_verifying_and_undoes_nothing(env):
    client, services = env
    inc, plan, act = _executed_F(client, services)
    r = services.remediation
    now = r.clock.now()
    limit = r.config.stuck_verifying_minutes
    assert r.check_stuck(now + timedelta(minutes=limit - 1)) == []
    assert status(client, inc) == "VERIFYING"
    assert r.check_stuck(now + timedelta(minutes=limit + 1)) == [inc]
    assert status(client, inc) == "ESCALATED"
    esc = events(client, inc, "incident_escalated")[-1]["payload"]
    assert esc["stuck"]["status"] == "VERIFYING" and "Nothing was undone" in esc["reason"]
    assert _live(services, plan, act) == {f["field"]: f["to_value"] for f in act["args"]["fields"]}
    assert r.check_stuck(now + timedelta(minutes=limit + 5)) == [], "escalated once"


def test_watchdog_counts_only_the_time_this_worker_was_up(env):
    client, services = env
    inc, plan, act = _executed_F(client, services)
    r = services.remediation
    now = r.clock.now()
    limit = r.config.stuck_verifying_minutes
    r._started = now + timedelta(minutes=limit)    # the worker came back long after the step was queued
    assert r.check_stuck(now + timedelta(minutes=limit + 1)) == [], "the queued job runs first"
    assert r.check_stuck(now + timedelta(minutes=2 * limit + 1)) == [inc]


def test_the_worker_runs_the_watchdog(env):
    assert any(getattr(f, "__name__", "") == "stuck_steps" for f in jobs.PERIODIC)


# ------------------------------------------------------------------ Git path

def test_the_plan_escalate_step_closes_an_unmerged_revert_pr(env):
    client, services = env
    _mode(services, "git_pr")
    inc, _ = open_variant(services, "gitops-revert-conflict", "RUN-0111")
    plan = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    assert saga_of(client, inc)["status"] == "waiting_approval"
    esc = next(a for a in plan["actions"] if a["kind"] == "escalate")
    r = client.post(f"/api/incidents/{inc}/actions", headers=SRE,
                    json={"plan_id": plan["id"], "action_id": esc["id"], "idempotency_key": "esc-1"})
    assert r.status_code == 200, r.text
    saga = saga_of(client, inc)
    assert saga["status"] == "compensated" and saga["pr"]["state"] == "closed"
    assert status(client, inc) == "ESCALATED"


def test_stop_and_roll_back_reverts_a_merged_pr_in_git(env):
    client, services = env
    _mode(services, "git_pr")
    inc, _ = open_variant(services, "gitops-revert-conflict", "RUN-0112")
    plan = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    act = primary(plan)
    client.post(f"/api/incidents/{inc}/approvals", headers=PLATFORM,
                json={"action_id": act["id"], "decision": "approve", "rationale": "go"})
    r = client.post(f"/api/incidents/{inc}/actions", headers=SRE,
                    json={"plan_id": plan["id"], "action_id": act["id"], "idempotency_key": "m-1"})
    assert r.json()["outcome"] == "applied" and status(client, inc) == "VERIFYING"
    assert steps(saga_of(client, inc))["merge"] == "done"

    # stop without roll back keeps the merged fix
    r = client.post(f"/api/incidents/{inc}/stop", headers=SRE, json={"reason": "pause"})
    assert r.json()["prs_kept"] and saga_of(client, inc)["status"] != "compensated"
    # roll back reverts the merge in Git and resyncs
    r = client.post(f"/api/incidents/{inc}/stop", headers=SRE, json={"reason": "undo", "roll_back": True})
    assert r.status_code == 200 and r.json()["prs_compensated"][0]["merged"] is True
    saga = saga_of(client, inc)
    assert saga["status"] == "compensated"
    assert "revert_merge" in [c["compensation"] for c in saga["compensations"]]
    assert git(repo_root(services, saga["run_id"]), "log", "-1", "--format=%s", "main").startswith("Revert")
