"""Git-first remediation as a Saga (R11, statement Figure 10). Owner: Ebratul.

    safety_chain -> open_pr -> ci -> approval -> merge -> sync -> verify

Each step is recorded as a `saga_step` event (step, status, detail). The steps up to CI only propose a
change (a branch and a PR; nothing reaches the cluster), so they run as soon as the safety chain does
not refuse. Merging needs a named human (L1 for every R11 Git remediation). Sync waits for the GitOps
controller to apply Git to the cluster and confirms the live value; verify is VerifyService's job.

Compensations run in reverse order of the steps that completed:
    sync  -> resync (the controller applies Git again after the merge is reverted)
    merge -> revert_merge (a revert commit on main; history is never rewritten)
    open_pr -> close_pr (the branch is deleted, the PR is closed)
and `saga_compensated` lists what ran. The saga's state is a plain dict stored by RemediationRepo.
Every Git or controller call runs inside a `saga.<step>` span (CONTRACTS.md, R13) through the injected
`trace` context manager factory; the domain only sees a callable.
"""
from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from datetime import datetime
from typing import Any, Protocol

from sardar.domain.events import EventType as E

STEPS: tuple[str, ...] = ("safety_chain", "open_pr", "ci", "approval", "merge", "sync", "verify")
COMPENSATION: dict[str, str] = {"sync": "resync", "merge": "revert_merge", "open_pr": "close_pr"}


class GitPort(Protocol):
    def ensure(self, snapshot: Any) -> dict: ...
    def preview(self, run_id: str, spec: dict) -> dict: ...
    def open_pr(self, run_id: str, spec: dict) -> dict: ...
    def ci(self, run_id: str, pr: dict, spec: dict) -> list[dict]: ...
    def merge(self, run_id: str, pr: dict, message: str, approver: str) -> dict: ...
    def close(self, run_id: str, pr: dict) -> dict: ...
    def revert_merge(self, run_id: str, pr: dict) -> dict: ...
    def values(self, run_id: str, path: str, fields: Any, ref: str = "main") -> dict: ...
    def log(self, run_id: str, limit: int = 20) -> list[dict]: ...


class SyncPort(Protocol):
    def sync(self, snapshot: Any, spec: dict, revision: str) -> dict: ...


def pr_spec(action: Any) -> dict:
    """The PR an open_revert_pr action describes (args come from the ladder)."""
    a = action.args
    return {"branch": a["branch"], "path": a["path"], "fields": a["fields"], "title": a["title"],
            "body": a.get("body", ""), "protect": a.get("protect", []), "object_ref": a["object_ref"]}


def new_saga(saga_id: str, incident_id: str, plan_id: str, action_id: str, run_id: str) -> dict:
    return {"id": saga_id, "incident_id": incident_id, "plan_id": plan_id, "action_id": action_id,
            "run_id": run_id, "status": "running", "pr": None, "checks": [], "compensations": [],
            "steps": [{"name": n, "status": "pending", "detail": {}, "at": None} for n in STEPS]}


def step(saga: dict, name: str) -> dict:
    return next(s for s in saga["steps"] if s["name"] == name)


Trace = Callable[..., AbstractContextManager]


def no_trace(name: str, **attrs: Any) -> AbstractContextManager:
    return nullcontext()


class GitRevertSaga:
    def __init__(self, git: GitPort, sync: SyncPort, emit: Callable[[str, dict], None],
                 now: Callable[[], datetime], trace: Trace | None = None) -> None:
        self.git = git
        self.sync_port = sync
        self.emit = emit                  # records an event on the incident
        self.now = now
        self.trace = trace or no_trace    # span("saga.<step>", ...) in the app

    def _span(self, saga: dict, name: str) -> AbstractContextManager:
        return self.trace(f"saga.{name}", incident_id=saga["incident_id"], run_id=saga["run_id"],
                          saga_id=saga["id"], action_id=saga["action_id"])

    def mark(self, saga: dict, name: str, status: str, **detail: Any) -> None:
        s = step(saga, name)
        s.update(status=status, detail={**s["detail"], **detail}, at=self.now().isoformat())
        self.emit(E.SAGA_STEP, {"saga_id": saga["id"], "action_id": saga["action_id"], "step": name,
                                "status": status, "detail": detail})

    # ------------------------------------------------------------------ proposal half
    def open(self, saga: dict, action: Any, snapshot: Any, gate: dict) -> dict:
        """safety_chain -> open_pr -> ci, then wait for approval. Returns the saga."""
        spec = pr_spec(action)
        holds = [d["guard"] for d in gate.get("decisions", []) if d["verdict"] != "allow"]
        self.mark(saga, "safety_chain", "done", verdict=gate.get("verdict"), holds=holds)
        try:
            with self._span(saga, "open_pr"):
                repo = self.git.ensure(snapshot)
                pr = self.git.open_pr(saga["run_id"], spec)
        except Exception as exc:  # noqa: BLE001 - a git failure is a saga failure, never a crash
            self.mark(saga, "open_pr", "failed", error=str(exc))
            return self.compensate(saga, f"could not open the PR: {exc}")
        saga["pr"] = pr
        self.mark(saga, "open_pr", "done", branch=pr["branch"], base=pr["base"][:7], head=pr["head"][:7],
                  repo=repo.get("path"), title=pr["title"])
        try:
            with self._span(saga, "ci"):
                checks = self.git.ci(saga["run_id"], pr, spec)
        except Exception as exc:  # noqa: BLE001 - CI that cannot run is a failed check, never a crash
            self.mark(saga, "ci", "failed", error=str(exc))
            return self.compensate(saga, f"CI could not run: {exc}")
        saga["checks"] = checks
        failed = [c for c in checks if not c["ok"]]
        if failed:
            self.mark(saga, "ci", "failed", checks=checks)
            return self.compensate(saga, "CI failed: " + "; ".join(f"{c['name']}: {c['detail']}" for c in failed))
        self.mark(saga, "ci", "done", checks=checks)
        self.mark(saga, "approval", "waiting", reason="merging a revert PR needs a named human (L1 for R11)")
        saga["status"] = "waiting_approval"
        return saga

    # ------------------------------------------------------------------ approved half
    def merge_and_sync(self, saga: dict, action: Any, snapshot: Any, approver: str, rationale: str) -> dict:
        spec = pr_spec(action)
        self.mark(saga, "approval", "done", approver=approver, rationale=rationale)
        try:
            with self._span(saga, "merge"):
                merged = self.git.merge(saga["run_id"], saga["pr"], spec["title"], approver)
        except Exception as exc:  # noqa: BLE001
            self.mark(saga, "merge", "failed", error=str(exc))
            return self.compensate(saga, f"merge failed: {exc}")
        saga["pr"] = {**saga["pr"], "merge_sha": merged["merge_sha"], "state": "merged"}
        self.mark(saga, "merge", "done", merge_sha=merged["merge_sha"][:7])
        return self.sync(saga, action, snapshot)

    def sync(self, saga: dict, action: Any, snapshot: Any) -> dict:
        """Ask the controller to apply the merged revision and confirm the live value. A deny window leaves
        the saga in `waiting_sync` (the merge stays; nothing is compensated) and the worker calls this
        again with the run's clock moved on; a sync that raises or does not confirm is compensated."""
        spec = pr_spec(action)
        was_waiting = saga.get("status") == "waiting_sync"
        try:
            with self._span(saga, "sync"):
                result = self.sync_port.sync(snapshot, spec, saga["pr"]["merge_sha"])
        except Exception as exc:  # noqa: BLE001 - after a merge, a crash here must still compensate
            self.mark(saga, "sync", "failed", error=str(exc))
            return self.compensate(saga, f"sync failed: {exc}", snapshot, spec)
        if result.get("deferred"):
            if not was_waiting:   # one saga_step per state change, not one per worker tick
                self.mark(saga, "sync", "waiting", **{k: v for k, v in result.items() if k != "ok"})
            saga["status"] = "waiting_sync"
            return saga
        if not result.get("ok"):
            self.mark(saga, "sync", "failed", **{k: v for k, v in result.items() if k != "ok"})
            return self.compensate(saga, f"sync not confirmed: {result.get('reason')}", snapshot, spec)
        self.mark(saga, "sync", "done", **{k: v for k, v in result.items() if k != "ok"})
        self.mark(saga, "verify", "running", reason="cause removed and symptom resolved are checked next")
        saga["status"] = "verifying"
        return saga

    def finish(self, saga: dict, recovered: bool, note: str) -> dict:
        self.mark(saga, "verify", "done" if recovered else "failed", note=note)
        saga["status"] = "done" if recovered else "verify_failed"
        return saga

    # ------------------------------------------------------------------ compensation
    def compensate(self, saga: dict, reason: str, snapshot: Any = None, spec: dict | None = None) -> dict:
        ran = []
        merged = step(saga, "merge")["status"] == "done"
        todo = []
        for s in reversed(saga["steps"]):
            comp = COMPENSATION.get(s["name"])
            # a sync that failed part-way may have written some fields: resync whenever the merge landed
            if comp is None or not (s["status"] == "done" or (comp == "resync" and merged and s["status"] == "failed")):
                continue
            if comp == "resync" and (snapshot is None or spec is None):
                continue
            todo.append((s, comp))
        # the controller applies Git again only after the merge is reverted, so resync runs after revert_merge
        todo.sort(key=lambda t: {"revert_merge": 0, "resync": 1, "close_pr": 2}[t[1]])
        for s, comp in todo:
            try:
                with self._span(saga, comp):
                    if comp == "resync":
                        detail = self.sync_port.sync(snapshot, spec, "revert")
                    elif comp == "revert_merge":
                        detail = self.git.revert_merge(saga["run_id"], saga["pr"])
                    else:
                        detail = self.git.close(saga["run_id"], saga["pr"])
                s["status"] = "compensated"
                ran.append({"step": s["name"], "compensation": comp, "ok": True, "detail": detail})
            except Exception as exc:  # noqa: BLE001 - record and keep compensating the rest
                ran.append({"step": s["name"], "compensation": comp, "ok": False, "error": str(exc)})
        if saga.get("pr") and any(r["compensation"] == "close_pr" and r["ok"] for r in ran):
            saga["pr"] = {**saga["pr"], "state": "closed"}
        saga["compensations"] = saga.get("compensations", []) + ran
        saga["status"] = "compensated"
        saga["reason"] = reason
        self.emit(E.SAGA_COMPENSATED, {"saga_id": saga["id"], "action_id": saga["action_id"], "reason": reason,
                                       "compensations": ran})
        return saga
