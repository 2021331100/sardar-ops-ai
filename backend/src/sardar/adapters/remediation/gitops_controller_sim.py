"""GitOps controller stand-in (R11, statement Appendix B). Owner: Ebratul.

Two behaviours, read from the run's declared controllers (fixture context):
  Argo-style  self_heal: syncs Git to the cluster on its own and reverts any out-of-band change within
              `revert_within_seconds` (30 s), with a growing self-heal backoff
  Flux-style  interval: reconciles every `interval` (10 m); an out-of-band fix looks fine until the next
              reconcile, then is silently put back to Git's value
A deny sync window stops both until it closes (unless manual sync is allowed).

`sync()` is the saga's "sync confirmed" step: the controller applies the merged revision and the live
value is read back and compared with Git. With no controller declared for the path, the merged revision
is applied directly from Git (the run has no reconciler to wait for).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from sardar.adapters.remediation.git_pr import GitPrAdapter
from sardar.adapters.remediation.simulated_cluster import SimulatedCluster


class GitOpsControllerSim:
    def __init__(self, db_path: str | Path, git: GitPrAdapter) -> None:
        self.db_path = db_path
        self.git = git

    def state(self, snapshot: Any, object_ref: str) -> dict:
        return SimulatedCluster(self.db_path, snapshot).controller_state(object_ref)

    def sync(self, snapshot: Any, spec: dict, revision: str) -> dict:
        cluster = SimulatedCluster(self.db_path, snapshot)
        ref = spec["object_ref"]
        state = cluster.controller_state(ref)
        name = state.get("name") or "none"
        if state.get("sync_window_active"):
            until = state.get("sync_window_until")
            return {"ok": False, "deferred": True, "controller": name, "mode": state.get("mode"),
                    "reason": f"{name} deny sync window is active{' until ' + until if until else ''}: Git holds "
                              f"the fix now and the controller applies it when the window closes"}
        fields = [f["field"] for f in spec["fields"]]
        values = self.git.values(snapshot.run.id, spec["path"], fields)
        head = self.git.repo(snapshot.run.id).head("main")
        written = cluster.write_from_git(ref, values, head, name)
        live = {f: cluster.current(ref, f) for f in fields}
        ok = all(str(live[f]) == str(values[f]) for f in fields)
        if state.get("mode") == "self_heal":
            how = (f"{name} auto-sync applied {head[:7]} (self-heal on; it also reverts out-of-band drift within "
                   f"{state.get('revert_within_seconds')} s, so Git is the only path that holds)")
        elif state.get("mode") == "interval":
            how = (f"{name} reconcile requested for {head[:7]} instead of waiting up to {state.get('interval_seconds')} s; "
                   f"an out-of-band fix would have been silently reverted at that reconcile")
        else:
            how = f"applied {head[:7]} from Git: no GitOps controller is declared for this path"
        return {"ok": ok, "controller": name, "mode": state.get("mode") or "none", "revision": head[:7],
                "git": values, "live": live, "written": written, "how": how,
                "reason": None if ok else f"live {live} does not match Git {values}"}
