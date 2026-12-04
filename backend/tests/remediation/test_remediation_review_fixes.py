"""Regression tests for the PR #18 review: each case the review found, as it would show in a demo.

1 load_shed verifies when a self-healing controller owns the cause object (and a merged PR supersedes a
  direct write)
2 a CI or sync step that raises is compensated, the key is finished and the incident is not left EXECUTING
3 CI's merge check works on git older than 2.38 (trial merge, always undone)
4 the notification relay: a bad event never blocks the cursor, one process per batch, the inbox read
  survives a failing catch-up
6 git sequences on one run's repository are serialised
7 a half-built repository is rebuilt
8 an approval timeout closes the open revert PR
nits: the controller-revert tick reads the history once per action; an approval notice always has a body
"""
from __future__ import annotations

import dataclasses
import logging
import threading
from datetime import UTC, datetime, timedelta

from test_api_flow import AGENT, PLATFORM, SRE, events, primary, status
from test_controller_revert import _direct_fix, _window_left
from test_metastable import flow_M
from test_saga import _mode, git, open_variant, repo_root, saga_of, steps

from sardar.adapters.notification.relay import NotificationRelay
from sardar.adapters.remediation import git_pr
from sardar.app import deps
from sardar.app.config import settings
from sardar.domain.events import DomainEvent
from sardar.domain.events import EventType as E
from sardar.domain.remediation.notifications import NotificationHub, render
from sardar.domain.verify.service import out_of_band_write

# ------------------------------------------------------------------ 1 load_shed under a self-healing controller

def test_load_shed_verifies_when_a_self_healing_controller_owns_the_cause(env, monkeypatch):
    client, services = env
    feed = services.remediation.feed
    original = feed.snapshot

    def self_healing(run):
        snap = original(run)
        return dataclasses.replace(snap, controllers=tuple({**c, "self_heal": True} for c in snap.controllers))

    monkeypatch.setattr(feed, "snapshot", self_healing)
    flow_M(client, services)   # plan -> approve -> load_shed -> verified recovered, one plan, no loop


def test_only_a_direct_roll_back_after_the_last_git_sync_is_out_of_band():
    direct = {"kind": "roll_back", "args": {"via": "apply"}}
    assert out_of_band_write([direct])
    assert not out_of_band_write([{"kind": "load_shed", "args": {}}])
    assert not out_of_band_write([{"kind": "circuit_break", "args": {}}])
    assert not out_of_band_write([direct, {"kind": "open_revert_pr", "args": {}}]), "the merged PR supersedes it"
    assert out_of_band_write([{"kind": "open_revert_pr", "args": {}}, direct])


# ------------------------------------------------------------------ 2 a step that raises

def _approved_pr(client, services, run_id):
    _mode(services, "git_pr")
    inc, _ = open_variant(services, "gitops-revert-conflict", run_id)
    plan = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    act = primary(plan)
    client.post(f"/api/incidents/{inc}/approvals", headers=PLATFORM,
                json={"action_id": act["id"], "decision": "approve", "rationale": "go"})
    return inc, plan, act


def test_a_sync_that_raises_after_the_merge_is_compensated_not_stuck(env, monkeypatch):
    client, services = env
    inc, plan, act = _approved_pr(client, services, "RUN-0401")
    calls = []

    def boom(snapshot, spec, revision):
        calls.append(revision)
        raise RuntimeError("database is locked")

    monkeypatch.setattr(services.remediation.sync, "sync", boom)
    r = client.post(f"/api/incidents/{inc}/actions", headers=SRE,
                    json={"plan_id": plan["id"], "action_id": act["id"], "idempotency_key": "sync-raises"})
    assert r.status_code == 200 and r.json()["outcome"] == "failed"
    saga = saga_of(client, inc)
    assert saga["status"] == "compensated" and "sync failed: database is locked" in saga["reason"]
    assert [c["compensation"] for c in saga["compensations"]] == ["revert_merge", "resync", "close_pr"]
    assert git(repo_root(services, saga["run_id"]), "log", "-1", "--format=%s", "main").startswith("Revert")
    assert services.remediation.repo.get_key("sync-raises").state == "done"
    assert status(client, inc) == "ESCALATED"


def test_ci_that_raises_is_a_failed_check_and_closes_the_pr(env, monkeypatch):
    client, services = env
    _mode(services, "git_pr")
    monkeypatch.setattr(services.remediation.git, "ci", lambda *a: (_ for _ in ()).throw(git_pr.GitError("no git")))
    inc, _ = open_variant(services, "gitops-revert-conflict", "RUN-0402")
    out = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()
    saga = saga_of(client, inc)
    assert steps(saga)["ci"] == "failed" and steps(saga)["open_pr"] == "compensated"
    assert "CI could not run" in saga["reason"] and out["next"] == "escalated"


# ------------------------------------------------------------------ 3 git older than 2.38

def test_ci_merge_check_falls_back_on_old_git(env, monkeypatch):
    client, services = env
    monkeypatch.setattr(git_pr, "git_version", lambda: (2, 34))
    inc, plan, act = _approved_pr(client, services, "RUN-0403")
    saga = saga_of(client, inc)
    mergeable = next(c for c in saga["checks"] if c["name"] == "mergeable")
    assert mergeable["ok"], mergeable
    root = repo_root(services, saga["run_id"])
    assert git(root, "status", "--porcelain") == "" and git(root, "rev-parse", "--abbrev-ref", "HEAD").strip() == "main"

    # a conflicting change on main (the same field, another value) is caught; the trial merge leaves nothing
    adapter = services.remediation.git
    spec = {"path": act["args"]["path"], "fields": act["args"]["fields"], "protect": []}
    repo = adapter.repo(saga["run_id"])
    doc = repo.read(spec["path"])
    git_pr._set_path(doc, spec["fields"][0]["field"], "999")
    (root / spec["path"]).write_text(git_pr._dump(doc))
    repo.git("commit", "-qam", "conflicting change on main")   # sets its own author: CI has no git identity
    checks = adapter.ci(saga["run_id"], saga["pr"], spec)
    assert not next(c for c in checks if c["name"] == "mergeable")["ok"]
    assert git(root, "status", "--porcelain") == "" and git(root, "rev-parse", "--abbrev-ref", "HEAD").strip() == "main"


# ------------------------------------------------------------------ 4 notifications

def _event(seq: int, type_: str, payload: dict) -> DomainEvent:
    return DomainEvent(f"EV-{seq}", seq, "INC-1", "incident", type_, "auto-agent", "agent",
                       datetime(2026, 12, 4, tzinfo=UTC), payload, None)


def test_an_event_that_fails_to_render_is_skipped_not_blocking():
    got, errors = [], []

    class Keep:
        def notify(self, notice):
            got.append(notice.title)

    hub = NotificationHub([Keep()], on_error=lambda name, exc: errors.append(name))
    assert hub.publish(_event(1, E.APPROVAL_REQUESTED, {"reasons": 5})) is None   # not a list: render raises
    hub.publish(_event(2, E.INCIDENT_ESCALATED, {"reason": "x"}))
    assert got == ["Escalated to a human"] and errors and errors[0].startswith("render approval_requested")


def test_one_process_publishes_each_batch(env):
    client, services = env
    from test_api_flow import open_attributed
    open_attributed(services, "F")
    store = deps.services().store
    sent = []

    class Count:
        def notify(self, notice):
            sent.append(notice.event_id)

    a = NotificationRelay(store, NotificationHub([Count()]), settings().db_path)
    b = NotificationRelay(store, NotificationHub([Count()]), settings().db_path)
    read = a.cursor()
    events_now = store.stream(after_seq=read, limit=500)
    assert a._claim(read, max(e.seq for e in events_now))
    assert not b._claim(read, max(e.seq for e in events_now)), "the second process lost the race"
    assert b.tick() == 0 and sent == []


def test_the_inbox_read_survives_a_failing_catch_up(env, monkeypatch, caplog):
    client, services = env
    from sardar.adapters.remediation import jobs

    class Broken:
        def tick(self):
            raise RuntimeError("database is locked")

    monkeypatch.setattr("sardar.app.routers.approvals.notifications", lambda s: Broken())
    with caplog.at_level(logging.WARNING):
        r = client.get("/api/notifications")
    assert r.status_code == 200 and "items" in r.json()
    assert jobs  # the worker's tick is the one that delivers later


def test_an_approval_notice_always_says_why():
    n = render(_event(3, E.APPROVAL_REQUESTED, {"kind": "open_revert_pr", "target": "DestinationRule/x",
                                                "holds": [], "reasons": [],
                                                "reason": "merging a revert PR needs a named human (L1 for R11)"}))
    assert n.body == "merging a revert PR needs a named human (L1 for R11)"
    bare = render(_event(4, E.APPROVAL_REQUESTED, {"kind": "load_shed", "target": "service:x"}))
    assert bare.body and not bare.body.startswith("held by ")


# ------------------------------------------------------------------ 6 lock, 7 rebuild

def test_git_sequences_on_one_run_wait_for_each_other(env):
    client, services = env
    inc, plan, act = _approved_pr(client, services, "RUN-0404")
    adapter, run_id = services.remediation.git, saga_of(client, inc)["run_id"]
    done = threading.Event()

    def close():
        adapter.close(run_id, {"branch": "no-such-branch"})
        done.set()

    with adapter._locked(run_id):
        t = threading.Thread(target=close)
        t.start()
        assert not done.wait(0.3), "the second sequence must wait while the first holds the lock"
    t.join(5)
    assert done.is_set()


def test_a_half_built_repository_is_rebuilt(env):
    client, services = env
    _mode(services, "git_pr")
    inc, _ = open_variant(services, "gitops-revert-conflict", "RUN-0405")
    plan = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    snapshot = services.remediation.get_plan(plan["id"]).snapshot
    adapter = services.remediation.git
    repo = adapter.repo(snapshot.run.id)
    full = repo.git("log", "--format=%s", "main")

    # a build that stopped right after `git init`: the marker is still there, main does not resolve
    git_pr.remove_tree(repo.root)
    repo.root.mkdir(parents=True)
    repo.git("init", "-q", "-b", "main")
    (repo.root.parent / ".building").touch()

    out = adapter.ensure(snapshot)
    assert out["created"] and out["head"] == repo.head()
    assert not (repo.root.parent / ".building").exists()
    assert repo.git("log", "--format=%s", "main") == full
    assert adapter.ensure(snapshot)["created"] is False


# ------------------------------------------------------------------ 8 approval timeout closes the PR

def test_an_approval_timeout_closes_the_open_revert_pr(env):
    client, services = env
    svc = services.remediation
    _mode(services, "git_pr")
    inc, _ = open_variant(services, "gitops-revert-conflict", "RUN-0406")
    client.post(f"/api/incidents/{inc}/plans", headers=AGENT)
    saga = saga_of(client, inc)
    assert saga["status"] == "waiting_approval"
    branch = saga["pr"]["branch"]
    assert svc.check_timeouts(now=datetime.now(UTC) + timedelta(minutes=svc.config.approval_timeout_minutes + 1))
    saga = saga_of(client, inc)
    assert saga["status"] == "compensated" and "approval timed out" in saga["reason"]
    assert not git(repo_root(services, saga["run_id"]), "branch", "--list", branch).strip()
    assert status(client, inc) == "ESCALATED" and events(client, inc, "approval_timed_out")


# ------------------------------------------------------------------ nit: controller-revert tick cost

def test_the_controller_revert_tick_reads_history_once_per_action(env, monkeypatch):
    client, services = env
    svc = services.remediation
    inc, plan, rb, ctx = _direct_fix(client, services, "RUN-0407")
    key = svc.repo.get_key("sw-direct")
    after = key.created_at + _window_left(ctx) + timedelta(minutes=1)
    reads = []
    original = svc.store.history
    monkeypatch.setattr(svc.store, "history", lambda i: reads.append(i) or original(i))
    assert svc.check_controller_reverts(now=key.created_at) == [] and reads == [], "not due: no history read"
    assert svc.check_controller_reverts(now=after) == [rb["id"]]
    n = len(reads)
    assert svc.check_controller_reverts(now=after + timedelta(minutes=1)) == []
    assert len(reads) == n, "an action already handled is not read again"


# ------------------------------------------------------------------ Windows: no fcntl

def test_the_lock_uses_msvcrt_where_there_is_no_fcntl(monkeypatch, tmp_path):
    """Windows has no fcntl: the per-run lock takes msvcrt.locking on byte 0 and always releases it."""
    import sys
    import types

    calls = []
    fake = types.SimpleNamespace(LK_LOCK=1, LK_UNLCK=0,
                                 locking=lambda fd, mode, n: calls.append(("lock" if mode == 1 else "unlock", n)))
    monkeypatch.setitem(sys.modules, "fcntl", None)       # `import fcntl` raises ImportError
    monkeypatch.setitem(sys.modules, "msvcrt", fake)
    with open(tmp_path / ".git-lock", "a+b") as fh:
        with git_pr.file_lock(fh):
            assert calls == [("lock", 1)]
        assert calls == [("lock", 1), ("unlock", 1)]
        try:
            with git_pr.file_lock(fh):
                raise RuntimeError("git failed")
        except RuntimeError:
            pass
    assert calls[-1] == ("unlock", 1), "released even when the git sequence fails"


def test_remove_tree_deletes_read_only_git_objects(tmp_path):
    import os
    import stat

    obj = tmp_path / "repo" / ".git" / "objects" / "ab" / "cdef"
    obj.parent.mkdir(parents=True)
    obj.write_text("blob")
    os.chmod(obj, stat.S_IREAD)   # git writes objects read-only; Windows will not delete such a file
    git_pr.remove_tree(tmp_path / "repo")
    assert not (tmp_path / "repo").exists()
