"""R11 Git-first remediation saga on a real local Git repository, through the API.

safety chain -> revert PR (field-level patch) -> CI -> human approval -> merge -> controller sync -> verify,
each step a saga_step event; reject or a failed step compensates in reverse (saga_compensated).
Values and IDs are read from the fixtures, never typed in.
"""
from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

from test_api_flow import AGENT, FIXTURES, PLATFORM, SRE, events, open_attributed, primary, status

from sardar.app import deps
from sardar.domain.events import EventType as E
from sardar.domain.remediation.ports import RunInfo
from sardar.domain.safety.context import window_state
from sardar.domain.types import Anomaly, Status

VARIANTS = FIXTURES / "advanced" / "variants"


def _mode(services, value: str):
    services.remediation.mode = lambda: value


def open_variant(services, name: str, run_id: str = "RUN-0101") -> tuple[str, dict]:
    """Incident on a Part II variant; the cause is the latest Git change to the field that broke."""
    data = json.loads((VARIANTS / f"{name}.json").read_text())
    start = datetime.fromisoformat(data["window"]["start"])
    end = datetime.fromisoformat(data["window"]["end"])
    info = RunInfo(run_id, name, "corrected", start, end, end)
    services.runs.register(info)
    snap = services.remediation.feed.snapshot(info)
    git = [c for c in snap.changes if c.source == "git" and c.field and c.at <= end
           and c.object_name == "ledger-service" and c.field.endswith("maxConnections")]
    cause = max(git, key=lambda c: c.at)
    svc = deps.incident_command()
    inc = svc.open(Anomaly(run_id, "payments-api", "availability", f"availability:payments-api:{run_id}",
                           datetime.now(UTC), None, {}), "auto-agent")
    svc.transition(inc.id, Status.ATTRIBUTING, "attributing", "auto-agent", "agent")
    attribution = {
        "verdict": "attributed", "failure_mode": "pool_overflow", "intent": "unknown", "intent_reason": None,
        "cause": {"object_ref": f"{cause.object_kind}/{cause.object_name}", "field": cause.field,
                  "previous": cause.previous, "current": cause.current, "change_event_id": cause.id,
                  "source": "git", "mechanism": "UO pool overflow", "rank": 1, "reason": "test", "evidence": []},
        "candidates": [], "ruled_out": [], "missing_evidence": [], "unknowns": [], "narrative": "",
        "injection_flags": [], "sources_searched": ["git"], "produced_by": "rules",
    }
    svc.record(inc.id, E.CAUSE_ATTRIBUTED, "auto-agent", "agent", {"attribution": attribution})
    svc.transition(inc.id, Status.ATTRIBUTED, "cause attributed", "auto-agent", "agent")
    return inc.id, {"cause": cause, "changes": snap.changes, "data": data}


def saga_of(client, inc) -> dict:
    sagas = client.get(f"/api/incidents/{inc}/sagas").json()
    assert sagas, "no saga recorded"
    return sagas[-1]


def steps(saga) -> dict:
    return {s["name"]: s["status"] for s in saga["steps"]}


def repo_root(services, run_id) -> Path:
    return services.remediation.git.repo(run_id).root


def git(root: Path, *args) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout


# ------------------------------------------------------------------ revert conflict: field-level patch

def test_revert_conflict_is_a_field_level_patch_that_keeps_the_emergency_commit(env):
    client, services = env
    _mode(services, "git_pr")
    inc, fx = open_variant(services, "gitops-revert-conflict")
    out = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()
    plan = out["plan"]
    act = primary(plan)
    assert act["kind"] == "open_revert_pr"
    assert out["next"] == "awaiting_approval", out.get("reason")
    assert status(client, inc) == "AWAITING_APPROVAL"

    emergency = next(c for c in fx["changes"] if c.source == "git" and c.is_emergency)
    assert [p["field"] for p in act["args"]["protect"]] == [emergency.field]
    assert "Not `git revert" in act["args"]["body"]

    saga = saga_of(client, inc)
    assert steps(saga) == {"safety_chain": "done", "open_pr": "done", "ci": "done", "approval": "waiting",
                           "merge": "pending", "sync": "pending", "verify": "pending"}
    checks = {c["name"]: c for c in saga["checks"]}
    assert all(c["ok"] for c in checks.values()), checks
    assert emergency.change_record in checks["later_commits_kept"]["detail"]

    # the PR diff touches only the causing field; the EMERGENCY field keeps its value on the branch
    root = repo_root(services, saga["run_id"])
    diff = git(root, "diff", f"main...{saga['pr']['branch']}")
    changed = [line for line in diff.splitlines() if line.startswith(("+ ", "- ", "+  ", "-  "))]
    assert all("maxConnections" in line for line in changed), diff
    pending_field = emergency.field.rsplit(".", 1)[-1]
    assert f"{pending_field}: {emergency.current}" in git(root, "show", f"{saga['pr']['branch']}:{saga['pr']['path']}")
    # the repository carries the fixture's own history (authors and messages)
    log = git(root, "log", "--format=%ae|%s", "main")
    assert f"{emergency.author}|{emergency.message.splitlines()[0]}" in log

    # merge needs a named human: executing before approval is refused and recorded
    body = {"plan_id": plan["id"], "action_id": act["id"], "idempotency_key": "rc-merge"}
    r = client.post(f"/api/incidents/{inc}/actions", headers=SRE, json=body)
    assert r.status_code == 409 and r.json()["error"] == "APPROVAL_MISSING"

    client.post(f"/api/incidents/{inc}/approvals", headers=PLATFORM,
                json={"action_id": act["id"], "decision": "approve", "rationale": "field-level revert, CI green"})
    r = client.post(f"/api/incidents/{inc}/actions", headers=SRE, json=body)
    assert r.status_code == 200 and r.json()["outcome"] == "applied", r.text
    assert status(client, inc) == "VERIFYING"
    saga = saga_of(client, inc)
    assert steps(saga)["merge"] == "done" and steps(saga)["sync"] == "done"
    sync = next(s for s in saga["steps"] if s["name"] == "sync")["detail"]
    assert sync["controller"] == "argocd" and sync["live"] == sync["git"]

    # replaying the same key does not merge twice
    again = client.post(f"/api/incidents/{inc}/actions", headers=SRE, json=body).json()
    assert again["outcome"] == "replayed"
    assert git(root, "log", "--merges", "--format=%H", "main").count("\n") == 1

    v = client.post(f"/api/incidents/{inc}/verification", headers=AGENT).json()["verification"]
    assert v["cause_removed"] is True
    assert steps(saga_of(client, inc))["verify"] in ("done", "failed")
    assert len(events(client, inc, "saga_step")) >= 8


# ------------------------------------------------------------------ G: refused out of band, Git path offered

def test_G_simulated_refuses_and_escalates_but_offers_the_git_path(env):
    client, services = env
    _mode(services, "simulated")
    inc = open_attributed(services, "G")
    out = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()
    assert out["next"] == "escalated" and status(client, inc) == "ESCALATED"
    kinds = [a["kind"] for a in out["plan"]["actions"]]
    assert "open_revert_pr" in kinds and kinds.index("open_revert_pr") == kinds.index("roll_back") + 1
    pr = next(a for a in out["plan"]["actions"] if a["kind"] == "open_revert_pr")
    assert next(d for d in pr["gate"] if d["guard"] == "self_heal_ownership")["verdict"] == "allow"

    # the operator resumes and picks the Git path
    client.post(f"/api/incidents/{inc}/resume", headers=SRE, json={"reason": "fix it in Git"})
    r = client.post(f"/api/incidents/{inc}/actions", headers=SRE,
                    json={"plan_id": out["plan"]["id"], "action_id": pr["id"], "idempotency_key": "g-pr"})
    assert r.status_code == 200 and r.json()["outcome"] == "pr_opened", r.text
    assert status(client, inc) == "AWAITING_APPROVAL"


def test_G_in_git_mode_goes_through_git(env):
    client, services = env
    _mode(services, "git_pr")
    inc = open_attributed(services, "G")
    out = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()
    assert primary(out["plan"])["kind"] == "open_revert_pr" and out["next"] == "awaiting_approval"


# ------------------------------------------------------------------ compensation

def test_reject_closes_the_pr_and_records_the_compensation(env):
    client, services = env
    _mode(services, "git_pr")
    inc, _ = open_variant(services, "gitops-revert-conflict", "RUN-0102")
    plan = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    branch = saga_of(client, inc)["pr"]["branch"]
    client.post(f"/api/incidents/{inc}/approvals", headers=SRE,
                json={"action_id": plan["primary_action_id"], "decision": "reject", "rationale": "wrong object"})
    saga = saga_of(client, inc)
    assert saga["status"] == "compensated" and saga["pr"]["state"] == "closed"
    assert [c["compensation"] for c in saga["compensations"]] == ["close_pr"]
    assert branch not in git(repo_root(services, saga["run_id"]), "branch", "--list")
    assert events(client, inc, "saga_compensated")


def test_failed_ci_compensates_and_escalates(env, monkeypatch):
    client, services = env
    _mode(services, "git_pr")
    inc, _ = open_variant(services, "gitops-revert-conflict", "RUN-0103")
    real = services.remediation.git.ci
    monkeypatch.setattr(services.remediation.git, "ci", lambda run, pr, spec: [
        *real(run, pr, spec), {"name": "schema", "ok": False, "detail": "kubeconform: unknown field"}])
    out = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()
    assert out["next"] == "escalated"
    saga = saga_of(client, inc)
    assert steps(saga)["ci"] == "failed" and steps(saga)["open_pr"] == "compensated"
    assert "CI failed" in saga["reason"]


def test_failed_sync_reverts_the_merge(env, monkeypatch):
    client, services = env
    _mode(services, "git_pr")
    inc, _ = open_variant(services, "gitops-revert-conflict", "RUN-0104")
    plan = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    act = primary(plan)
    monkeypatch.setattr(services.remediation.sync, "sync", lambda snap, spec, rev: {
        "ok": False, "controller": "argocd", "reason": "sync failed: ComparisonError"})
    client.post(f"/api/incidents/{inc}/approvals", headers=PLATFORM,
                json={"action_id": act["id"], "decision": "approve", "rationale": "go"})
    r = client.post(f"/api/incidents/{inc}/actions", headers=SRE,
                    json={"plan_id": plan["id"], "action_id": act["id"], "idempotency_key": "sync-fail"})
    assert r.json()["outcome"] == "failed"
    saga = saga_of(client, inc)
    # the controller applies Git again only after the merge is reverted
    assert [c["compensation"] for c in saga["compensations"]] == ["revert_merge", "resync", "close_pr"]
    root = repo_root(services, saga["run_id"])
    assert git(root, "log", "-1", "--format=%s", "main").startswith("Revert")
    assert status(client, inc) == "ESCALATED"


# ------------------------------------------------------------------ Flux slow and sync window

def test_flux_slow_predicts_the_silent_revert_and_the_git_path_requests_a_reconcile(env):
    client, services = env
    _mode(services, "simulated")
    inc, _ = open_variant(services, "gitops-flux-slow", "RUN-0105")
    out = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()
    rb = next(a for a in out["plan"]["actions"] if a["kind"] == "roll_back")
    heal = next(d for d in rb["gate"] if d["guard"] == "self_heal_ownership")
    assert heal["verdict"] == "refuse" and heal["detail"]["controller"] == "flux"
    assert "next reconcile" in heal["reason"]
    assert out["next"] == "escalated"

    client.post(f"/api/incidents/{inc}/resume", headers=SRE, json={"reason": "use Git"})
    pr = next(a for a in out["plan"]["actions"] if a["kind"] == "open_revert_pr")
    client.post(f"/api/incidents/{inc}/actions", headers=SRE,
                json={"plan_id": out["plan"]["id"], "action_id": pr["id"], "idempotency_key": "flux-pr"})
    client.post(f"/api/incidents/{inc}/approvals", headers=PLATFORM,
                json={"action_id": pr["id"], "decision": "approve", "rationale": "Git path"})
    r = client.post(f"/api/incidents/{inc}/actions", headers=SRE,
                    json={"plan_id": out["plan"]["id"], "action_id": pr["id"], "idempotency_key": "flux-merge"})
    assert r.json()["outcome"] == "applied", r.text
    sync = next(s for s in saga_of(client, inc)["steps"] if s["name"] == "sync")["detail"]
    assert sync["mode"] == "interval" and "silently reverted" in sync["how"]


def test_sync_window_holds_the_merged_pr_and_the_worker_syncs_when_it_closes(env):
    client, services = env
    svc = services.remediation
    _mode(services, "git_pr")
    inc, ctx = open_variant(services, "gitops-sync-window", "RUN-0106")
    plan = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    act = primary(plan)
    client.post(f"/api/incidents/{inc}/approvals", headers=PLATFORM,
                json={"action_id": act["id"], "decision": "approve", "rationale": "go"})
    r = client.post(f"/api/incidents/{inc}/actions", headers=SRE,
                    json={"plan_id": plan["id"], "action_id": act["id"], "idempotency_key": "sw-merge"})
    # a deny window after the merge is a wait, not a failure: nothing is compensated or escalated
    assert r.json()["outcome"] == "waiting_sync"
    saga = saga_of(client, inc)
    assert saga["status"] == "waiting_sync" and steps(saga)["sync"] == "waiting" and steps(saga)["merge"] == "done"
    assert "deny sync window" in next(s for s in saga["steps"] if s["name"] == "sync")["detail"]["reason"]
    assert status(client, inc) == "EXECUTING" and not events(client, inc, "action_failed")
    waits = len(events(client, inc, "saga_step"))

    # the window's end, read from the fixture
    data = ctx["data"]
    end = datetime.fromisoformat(data["window"]["end"])
    left = window_state(data["context"]["sync_windows"][0], end)["until"] - end
    merged_at = datetime.fromisoformat(next(s for s in saga["steps"] if s["name"] == "merge")["at"])

    assert svc.retry_waiting_syncs(now=merged_at + left - timedelta(minutes=1)) == []
    assert len(events(client, inc, "saga_step")) == waits, "a tick inside the window records nothing"

    assert svc.retry_waiting_syncs(now=merged_at + left + timedelta(minutes=1)) == [saga["id"]]
    saga = saga_of(client, inc)
    assert saga["status"] == "verifying" and steps(saga)["sync"] == "done"
    assert status(client, inc) == "VERIFYING" and events(client, inc, "action_executed")
    assert svc.repo.get_key("sw-merge").result["outcome"] == "applied"
    assert svc.retry_waiting_syncs(now=merged_at + left + timedelta(minutes=2)) == []


def test_dry_run_shows_the_patch_without_opening_a_pr(env):
    client, services = env
    _mode(services, "simulated")
    inc, _ = open_variant(services, "gitops-revert-conflict", "RUN-0107")
    plan = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    pr = next(a for a in plan["actions"] if a["kind"] == "open_revert_pr")
    r = client.post(f"/api/incidents/{inc}/actions", headers=SRE,
                    json={"plan_id": plan["id"], "action_id": pr["id"], "idempotency_key": "dry", "dry_run": True})
    out = r.json()
    assert out["outcome"] == "dry_run" and "maxConnections" in out["result"]["diff"]
    assert client.get(f"/api/incidents/{inc}/sagas").json() == []


def test_each_git_and_controller_call_runs_in_a_saga_span():
    """R13: open_pr, ci, merge, sync and every compensation are `saga.<step>` spans."""
    from contextlib import contextmanager
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from sardar.domain.remediation.saga import GitRevertSaga, new_saga

    spans: list[tuple[str, dict]] = []

    @contextmanager
    def trace(name, **attrs):
        spans.append((name, attrs))
        yield

    class Git:
        def ensure(self, snapshot): return {"path": "/repo"}
        def open_pr(self, run_id, spec): return {"branch": spec["branch"], "base": "a" * 40, "head": "b" * 40,
                                                 "title": spec["title"], "state": "open"}
        def ci(self, run_id, pr, spec): return [{"name": "yaml", "ok": True, "detail": "parses"}]
        def merge(self, run_id, pr, message, approver): return {"merge_sha": "c" * 40}
        def revert_merge(self, run_id, pr): return {"revert_sha": "d" * 40}
        def close(self, run_id, pr): return {"closed": True}

    class Sync:
        def sync(self, snapshot, spec, revision): return {"ok": revision != "c" * 40, "reason": "drift"}

    action = SimpleNamespace(args={"branch": "sardar/x", "path": "a.yaml", "fields": [], "title": "Revert x",
                                   "object_ref": "DestinationRule/x"})
    runner = GitRevertSaga(Git(), Sync(), lambda t, p: None, lambda: datetime(2026, 12, 4, tzinfo=UTC), trace)
    saga = new_saga("SAGA-1", "INC-1", "PLAN-1", "ACT-1", "RUN-1")
    runner.open(saga, action, object(), {"verdict": "allow", "decisions": []})
    runner.merge_and_sync(saga, action, object(), "sre-1", "ok")

    assert [n for n, _ in spans] == ["saga.open_pr", "saga.ci", "saga.merge", "saga.sync",
                                     "saga.revert_merge", "saga.resync", "saga.close_pr"]
    assert spans[0][1] == {"incident_id": "INC-1", "run_id": "RUN-1", "saga_id": "SAGA-1", "action_id": "ACT-1"}
    assert saga["status"] == "compensated"
