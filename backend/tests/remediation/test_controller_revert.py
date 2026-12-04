"""A direct fix held only by a deny sync window, and the controller putting Git back (platform alert #3).

gitops-sync-window: the safety chain lets a human approve a direct roll_back while Argo CD is paused; once
the window closes Argo CD applies Git, which still holds the bad value. The worker tick records that as
`action_failed` with reason `controller_revert` (once), escalates the open incident, and alert #3 fires.
Times are read from the fixture's window, never typed in.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from test_api_flow import AGENT, PLATFORM, SRE, events, status
from test_guards import ARGO, WINDOW, git
from test_saga import _mode, open_variant

from sardar.adapters.remediation.jobs import PERIODIC, controller_reverts
from sardar.app import deps
from sardar.app.platform_ops import snapshot as platform_snapshot
from sardar.domain.alerts import CONTROLLER_REVERT, evaluate
from sardar.domain.remediation.drift import revert_due
from sardar.domain.remediation.notifications import render
from sardar.domain.safety.context import window_state


def _direct_fix(client, services, run_id="RUN-0301"):
    _mode(services, "simulated")
    inc, ctx = open_variant(services, "gitops-sync-window", run_id)
    plan = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    rb = next(a for a in plan["actions"] if a["kind"] == "roll_back")
    window = next(d for d in rb["gate"] if d["guard"] == "sync_window")
    assert window["verdict"] == "require_approval"
    client.post(f"/api/incidents/{inc}/approvals", headers=PLATFORM,
                json={"action_id": rb["id"], "decision": "approve", "rationale": "hold until the window closes"})
    r = client.post(f"/api/incidents/{inc}/actions", headers=SRE,
                    json={"plan_id": plan["id"], "action_id": rb["id"], "idempotency_key": "sw-direct"})
    assert r.json()["outcome"] == "applied", r.text
    return inc, plan, rb, ctx


def _window_left(ctx) -> timedelta:
    data = ctx["data"]
    end = datetime.fromisoformat(data["window"]["end"])
    w = data["context"]["sync_windows"][0]
    return window_state(w, end)["until"] - end


def test_the_controller_reverts_a_direct_fix_once_the_window_closes(env):
    client, services = env
    svc = services.remediation
    inc, plan, rb, ctx = _direct_fix(client, services)
    left = _window_left(ctx)
    key = svc.repo.get_key("sw-direct")
    ref, fld = rb["args"]["object_ref"], rb["args"]["field"]
    cluster = svc.clusters.for_run(svc.get_plan(plan["id"]).snapshot)
    assert str(cluster.current(ref, fld)) == str(rb["args"]["to_value"])

    # still inside the window: the fix holds
    assert svc.check_controller_reverts(now=key.created_at + left - timedelta(minutes=1)) == []
    assert str(cluster.current(ref, fld)) == str(rb["args"]["to_value"])

    # the window has closed: Argo CD applies Git again, recorded once
    after = key.created_at + left + timedelta(minutes=1)
    assert svc.check_controller_reverts(now=after) == [rb["id"]]
    assert svc.check_controller_reverts(now=after + timedelta(minutes=5)) == []
    assert str(cluster.current(ref, fld)) == str(rb["args"]["from_value"])

    failed = [e for e in events(client, inc, "action_failed") if e["payload"].get("reason") == CONTROLLER_REVERT]
    assert len(failed) == 1
    p = failed[0]["payload"]
    assert p["controller"] == "argocd" and p["action_id"] == rb["id"] and "revert PR" in p["message"]
    assert status(client, inc) == "ESCALATED"

    alert = next(a for a in evaluate(platform_snapshot(deps.services().store)) if a.rule.name == CONTROLLER_REVERT)
    assert alert.firing and alert.value == 1.0

    notice = render(next(e for e in deps.services().store.history(inc)
                         if e.type == "action_failed" and (e.payload or {}).get("reason") == CONTROLLER_REVERT))
    assert notice.title == f"argocd reverted roll_back on {rb['target']}"


def test_the_worker_tick_reverts_nothing_before_the_window_closes(env):
    client, services = env
    svc = services.remediation
    _direct_fix(client, services, "RUN-0302")
    # the worker's periodic hook runs the tick; with wall time just after the write, nothing is due yet
    assert controller_reverts in PERIODIC
    controller_reverts(deps.services())
    assert svc.check_controller_reverts(now=datetime.now(UTC)) == []


# ------------------------------------------------------------------ revert_due (domain, no I/O)

def test_revert_due_follows_the_controller_and_never_touches_the_git_path(kit):
    at = kit.ts("2026-12-03T02:05:00+06:00")
    action = kit.action()
    argo = kit.ctx(changes=[git(kit, "2026-12-03T01:00:00+06:00")], run_context={"controllers": [ARGO]})
    assert revert_due(argo, action, at, at + timedelta(seconds=29)) is None
    due = revert_due(argo, action, at, at + timedelta(seconds=31))
    assert due["controller"] == "argocd" and due["mode"] == "self_heal" and "30 s" in due["how"]

    flux = {"name": "flux", "path": "infra/mesh", "interval": "10m"}
    fctx = kit.ctx(changes=[git(kit, "2026-12-03T01:00:00+06:00")], run_context={"controllers": [flux]})
    assert revert_due(fctx, action, at, at + timedelta(minutes=9)) is None
    assert revert_due(fctx, action, at, at + timedelta(minutes=11))["mode"] == "interval"

    held = kit.ctx(changes=[git(kit, "2026-12-03T01:00:00+06:00")],
                   run_context={"controllers": [ARGO], "sync_windows": [WINDOW]})
    assert revert_due(held, action, at, at + timedelta(minutes=110)) is None      # window ends 04:00
    assert "window closed at 04:00" in revert_due(held, action, at, at + timedelta(minutes=116))["how"]

    pr = kit.action(kind="open_revert_pr")
    assert revert_due(argo, pr, at, at + timedelta(hours=1)) is None
    unowned = kit.ctx(changes=[git(kit, "2026-12-03T01:00:00+06:00")],
                      run_context={"controllers": [{**ARGO, "path": "infra/payments"}]})
    assert revert_due(unowned, action, at, at + timedelta(hours=1)) is None
