"""Simulated cluster: the Remediation port (CONTRACTS §4) over sim_cluster_state.

Each run starts from the fixture's config history (the latest value of every object/field at sim_now).
`apply` checks its precondition (the live value is what the plan expected), records before/after and
never deletes history; `undo` puts the previous value back. `controller_state` answers from the run's
controllers and sync windows, in the shape Milon's sim telemetry reads.
"""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from sardar.adapters.store.migrate import connect
from sardar.domain.codec import iso
from sardar.domain.remediation.model import UNDO_PREFIX
from sardar.domain.remediation.ports import SafetySnapshot
from sardar.domain.safety.context import (
    SafetyContext,
    active_deny_window,
    changes_to,
    owning_controllers,
    reconcile_behaviour,
)
from sardar.domain.types import Action, ActionResult

# kind -> (object_ref from args, field, value from args)
_SETTINGS = {
    "circuit_break": (lambda a: f"route:{a['route']}", "circuit_breaker", lambda a: "open"),
    "retry_with_backoff": (lambda a: f"route:{a['route']}", "retry_policy",
                           lambda a: json.dumps({k: a[k] for k in ("attempts", "backoff", "base_ms") if k in a})),
    "refresh": (lambda a: f"service:{a['service']}", "endpoints", lambda a: "refreshed"),
    "fall_back": (lambda a: f"service:{a['service']}", "fallback", lambda a: a.get("fallback")),
    "quarantine": (lambda a: f"pod:{a['pod']}", "quarantined", lambda a: "true"),
    "load_shed": (lambda a: f"service:{a['service']}", "load_shed", lambda a: a.get("level", "on")),
}


def initial_values(snapshot: SafetySnapshot) -> dict[tuple[str, str], str | None]:
    """Latest Git (or audit) value per object/field at sim_now."""
    values: dict[tuple[str, str], str | None] = {}
    for c in sorted((c for c in snapshot.changes if c.object_kind and c.field and c.at <= snapshot.run.sim_now
                     and c.source in ("git", "k8s_audit")), key=lambda c: c.at):
        values[(f"{c.object_kind}/{c.object_name}", c.field)] = c.current
    return values


class SimulatedCluster:
    def __init__(self, db_path: str | Path, snapshot: SafetySnapshot) -> None:
        self.db_path = Path(db_path)
        self.snapshot = snapshot
        self.run_id = snapshot.run.id
        self._seed()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        conn = connect(self.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")
        finally:
            conn.close()

    def _seed(self) -> None:
        now = iso(datetime.now(UTC))
        with self._tx() as conn:
            for (ref, fld), value in initial_values(self.snapshot).items():
                conn.execute("INSERT OR IGNORE INTO sim_cluster_state(run_id, object_ref, field, value, updated_at) "
                             "VALUES (?, ?, ?, ?, ?)", (self.run_id, ref, fld, value, now))

    # ------------------------------------------------------------------ reads
    def current(self, object_ref: str, field: str) -> str | None:
        conn = connect(self.db_path)
        try:
            r = conn.execute("SELECT value FROM sim_cluster_state WHERE run_id = ? AND object_ref = ? AND field = ?",
                             (self.run_id, object_ref, field)).fetchone()
        finally:
            conn.close()
        return r[0] if r else None

    def values(self) -> dict[tuple[str, str], str | None]:
        conn = connect(self.db_path)
        try:
            rows = conn.execute("SELECT object_ref, field, value FROM sim_cluster_state WHERE run_id = ?",
                                (self.run_id,)).fetchall()
        finally:
            conn.close()
        return {(r[0], r[1]): r[2] for r in rows}

    def history(self) -> list[dict]:
        conn = connect(self.db_path)
        try:
            rows = conn.execute("SELECT object_ref, field, before, after, action_id, idempotency_key, at "
                                "FROM sim_cluster_history WHERE run_id = ? ORDER BY seq", (self.run_id,)).fetchall()
        finally:
            conn.close()
        keys = ("object_ref", "field", "before", "after", "action_id", "idempotency_key", "at")
        return [dict(zip(keys, r, strict=True)) for r in rows]

    def controller_state(self, object_ref: str) -> dict:
        snap = self.snapshot
        ctx = SafetyContext(sim_now=snap.run.sim_now, changes=snap.changes, controllers=snap.controllers,
                            sync_windows=snap.sync_windows)
        for controller in owning_controllers(ctx, changes_to(ctx, object_ref)):
            behaviour = reconcile_behaviour(controller)
            if behaviour is None:
                continue
            window = active_deny_window(ctx, controller)
            seconds = behaviour["reverts_within_seconds"]
            return {
                "name": controller.get("name"), "path": controller.get("path"), "self_heal": True,
                "mode": behaviour["mode"],
                "revert_within_seconds": seconds if behaviour["mode"] == "self_heal" else None,
                "interval_seconds": seconds if behaviour["mode"] == "interval" else None,
                "backoff_seconds": behaviour["backoff_seconds"],
                "sync_window_active": window is not None,
                "sync_window_until": iso(window["until"]) if window and window.get("until") else None,
                "last_revert": next((c.raw for c in reversed(snap.changes) if c.source == "gitops"), None),
            }
        return {}

    # ------------------------------------------------------------------ writes
    def _target(self, action: Action, *, undo: bool = False) -> tuple[str, str, str | None, str | None]:
        """(object_ref, field, expected_before, new_value)."""
        a = action.undo if undo else action.args
        kind = (action.undo or {}).get("kind", action.kind) if undo else action.kind
        if kind in ("roll_back", "open_revert_pr"):
            return a["object_ref"], a["field"], None if undo else a.get("from_value"), a["to_value"]
        if undo and kind in ("remove_circuit_break", "unquarantine"):
            ref = f"route:{a['route']}" if "route" in a else f"pod:{a['pod']}"
            return ref, "circuit_breaker" if "route" in a else "quarantined", None, None
        if kind in _SETTINGS:
            ref, fld, val = _SETTINGS[kind]
            return ref(a), fld, None, val(a)
        raise ValueError(f"the simulated cluster cannot run {kind!r}")

    def _write(self, action: Action, key: str, dry_run: bool, undo: bool) -> ActionResult:
        spec = action.undo if undo else action.args
        kind = (action.undo or {}).get("kind", action.kind) if undo else action.kind
        if kind in ("roll_back", "open_revert_pr") and (spec or {}).get("fields"):
            return self._write_fields(action, key, dry_run, undo, spec)
        try:
            ref, fld, expected, value = self._target(action, undo=undo)
        except (KeyError, ValueError) as exc:
            return ActionResult(action.id, "failed", {}, {}, f"cannot apply {action.kind}: {exc}", None)
        before = self.current(ref, fld)
        if expected is not None and before is not None and str(before) != str(expected):
            return ActionResult(action.id, "failed", {"object_ref": ref, "field": fld, "value": before}, {},
                                f"precondition failed: {ref} {fld} is {before}, the plan expected {expected}", None)
        b = {"object_ref": ref, "field": fld, "value": before}
        a = {"object_ref": ref, "field": fld, "value": value}
        if dry_run:
            return ActionResult(action.id, "dry_run", b, a, f"would set {ref} {fld}: {before} -> {value}", None)
        now = iso(datetime.now(UTC))
        with self._tx() as conn:
            conn.execute("INSERT INTO sim_cluster_state(run_id, object_ref, field, value, updated_at) VALUES (?,?,?,?,?) "
                         "ON CONFLICT(run_id, object_ref, field) DO UPDATE SET value=excluded.value, "
                         "updated_at=excluded.updated_at", (self.run_id, ref, fld, value, now))
            conn.execute("INSERT INTO sim_cluster_history(run_id, object_ref, field, before, after, action_id, "
                         "idempotency_key, at) VALUES (?,?,?,?,?,?,?,?)",
                         (self.run_id, ref, fld, before, value, action.id, key, now))
        verb = "undid" if undo else "set"
        return ActionResult(action.id, "applied", b, a, f"{verb} {ref} {fld}: {before} -> {value}", None)

    def _write_fields(self, action: Action, key: str, dry_run: bool, undo: bool, spec: dict) -> ActionResult:
        """Several fields of one object as one step: every precondition first, then all or nothing."""
        ref = spec["object_ref"]
        fields = spec["fields"]
        before = {f["field"]: self.current(ref, f["field"]) for f in fields}
        if not undo:
            wrong = [f for f in fields if before[f["field"]] is not None and f.get("from_value") is not None
                     and str(before[f["field"]]) != str(f["from_value"])]
            if wrong:
                f = wrong[0]
                return ActionResult(action.id, "failed", {"object_ref": ref, "fields": before}, {},
                                    f"precondition failed: {ref} {f['field']} is {before[f['field']]}, "
                                    f"the plan expected {f['from_value']}", None)
        after = {f["field"]: f["to_value"] for f in fields}
        b, a = {"object_ref": ref, "fields": before}, {"object_ref": ref, "fields": after}
        changes = ", ".join(f"{k}: {before[k]} -> {v}" for k, v in after.items())
        if dry_run:
            return ActionResult(action.id, "dry_run", b, a, f"would set {ref} {changes}", None)
        now = iso(datetime.now(UTC))
        with self._tx() as conn:
            for fld, value in after.items():
                conn.execute("INSERT INTO sim_cluster_state(run_id, object_ref, field, value, updated_at) "
                             "VALUES (?,?,?,?,?) ON CONFLICT(run_id, object_ref, field) DO UPDATE SET "
                             "value=excluded.value, updated_at=excluded.updated_at", (self.run_id, ref, fld, value, now))
                conn.execute("INSERT INTO sim_cluster_history(run_id, object_ref, field, before, after, action_id, "
                             "idempotency_key, at) VALUES (?,?,?,?,?,?,?,?)",
                             (self.run_id, ref, fld, before[fld], value, action.id, key, now))
        return ActionResult(action.id, "applied", b, a, f"{'undid' if undo else 'set'} {ref} {changes}", None)

    def write_from_git(self, object_ref: str, values: dict[str, str | None], revision: str, controller: str) -> list[dict]:
        """The GitOps controller applies Git's values (saga sync, or a self-heal revert). History keeps it."""
        now = iso(datetime.now(UTC))
        written = []
        with self._tx() as conn:
            for fld, value in values.items():
                row = conn.execute("SELECT value FROM sim_cluster_state WHERE run_id = ? AND object_ref = ? AND field = ?",
                                   (self.run_id, object_ref, fld)).fetchone()
                before = row[0] if row else None
                if before is not None and str(before) == str(value):
                    continue
                conn.execute("INSERT INTO sim_cluster_state(run_id, object_ref, field, value, updated_at) "
                             "VALUES (?,?,?,?,?) ON CONFLICT(run_id, object_ref, field) DO UPDATE SET "
                             "value=excluded.value, updated_at=excluded.updated_at", (self.run_id, object_ref, fld, value, now))
                conn.execute("INSERT INTO sim_cluster_history(run_id, object_ref, field, before, after, action_id, "
                             "idempotency_key, at) VALUES (?,?,?,?,?,?,?,?)",
                             (self.run_id, object_ref, fld, before, value, f"controller:{controller}",
                              f"sync-{revision[:12]}", now))
                written.append({"field": fld, "before": before, "after": value})
        return written

    def apply(self, action: Action, idempotency_key: str, dry_run: bool) -> ActionResult:
        return self._write(action, idempotency_key, dry_run, undo=False)

    def undo(self, action: Action, idempotency_key: str) -> ActionResult:
        """Put back what this action's last apply found, field by field, from the history.

        The values come from the recorded `before`, not from the plan's undo spec, so a step whose spec cannot
        name the old value (retry_with_backoff: "restore previous") still gets it back. A field that someone
        changed since the apply (a controller, a human) is not overwritten: the undo fails and says so.
        The same key twice is one undo. Without a recorded apply the spec is used, as before."""
        if not action.undo:
            return ActionResult(action.id, "failed", {}, {}, f"{action.kind} has no undo", None)
        rows = [h for h in self.history() if h["action_id"] == action.id]
        mine = [h for h in rows if h["idempotency_key"] == idempotency_key]
        if mine:
            ref = mine[0]["object_ref"]
            return ActionResult(action.id, "applied", {"object_ref": ref, "fields": {h["field"]: h["before"] for h in mine}},
                                {"object_ref": ref, "fields": {h["field"]: h["after"] for h in mine}},
                                "already undone with this key; no second effect", None)
        applied = [h for h in rows if not str(h["idempotency_key"] or "").startswith(UNDO_PREFIX)]
        if not applied:
            return self._write(action, idempotency_key, False, undo=True)
        last_key = applied[-1]["idempotency_key"]
        group = [h for h in applied if h["idempotency_key"] == last_key]
        ref = group[0]["object_ref"]
        first: dict[str, dict] = {}
        for h in group:                 # one apply writes a field once; keep the first if it ever wrote twice
            first.setdefault(h["field"], h)
        live = {fld: self.current(ref, fld) for fld in first}
        moved = [fld for fld, h in first.items() if str(live[fld]) != str(h["after"])]
        b = {"object_ref": ref, "fields": live}
        if moved:
            fld = moved[0]
            return ActionResult(action.id, "failed", b, {},
                                f"not undone: {ref} {fld} is {live[fld]} now, {action.kind} set it to "
                                f"{first[fld]['after']}; something changed it since, so it is left as it is", None)
        restore = {fld: h["before"] for fld, h in first.items()}
        now = iso(datetime.now(UTC))
        with self._tx() as conn:
            for fld, value in restore.items():
                conn.execute("INSERT INTO sim_cluster_state(run_id, object_ref, field, value, updated_at) "
                             "VALUES (?,?,?,?,?) ON CONFLICT(run_id, object_ref, field) DO UPDATE SET "
                             "value=excluded.value, updated_at=excluded.updated_at", (self.run_id, ref, fld, value, now))
                conn.execute("INSERT INTO sim_cluster_history(run_id, object_ref, field, before, after, action_id, "
                             "idempotency_key, at) VALUES (?,?,?,?,?,?,?,?)",
                             (self.run_id, ref, fld, live[fld], value, action.id, idempotency_key, now))
        changes = ", ".join(f"{fld}: {live[fld]} -> {v}" for fld, v in restore.items())
        return ActionResult(action.id, "applied", b, {"object_ref": ref, "fields": restore},
                            f"undid {action.kind} on {ref} {changes}", None)


class SimulatedClusterFactory:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = db_path

    def for_run(self, snapshot: SafetySnapshot) -> SimulatedCluster:
        return SimulatedCluster(self.db_path, snapshot)
