"""The safety guards (R4). Each one answers a single question about one action.

Every guard has `name` and `check(action, ctx) -> GateDecision`. A refusal carries the
CONTRACTS §7 error code in `detail["error"]`. Reasons are written for the on-call
engineer: who, what, how long ago, and which rule.
"""
from __future__ import annotations

import re
from typing import Any, Protocol

from sardar.domain.remediation.model import (
    ALLOW,
    HUMAN_HANDOFF_KINDS,
    REFUSE,
    REQUIRE_APPROVAL,
    Action,
    Autonomy,
    GateDecision,
    IdempotencyClass,
    decision,
    rank,
)
from sardar.domain.safety.config import SafetyConfig
from sardar.domain.safety.context import (
    HUMAN,
    SafetyContext,
    active_deny_window,
    args_digest,
    changes_to,
    latest_per_field,
    looks_human,
    minutes_between,
    owning_controllers,
    parse_ref,
    reconcile_behaviour,
)

RECENT_HUMAN_CHANGE = "RECENT_HUMAN_CHANGE"
CONTROLLER_CONFLICT = "CONTROLLER_CONFLICT"
APPROVAL_MISSING = "APPROVAL_MISSING"
KILL_SWITCH_ON = "KILL_SWITCH_ON"
FORBIDDEN_ROLE = "FORBIDDEN_ROLE"
# Not yet in CONTRACTS §7; proposed to Sagor for app/errors.py (409).
ACTION_BUDGET_EXHAUSTED = "ACTION_BUDGET_EXHAUSTED"

GIT_PATH_KINDS = frozenset({"open_revert_pr"})


class Guard(Protocol):
    name: str

    def check(self, action: Action, ctx: SafetyContext) -> GateDecision: ...


def _fmt_minutes(value: float) -> str:
    whole = int(value)
    return f"{whole} min" if whole >= 1 else "under 1 min"


def _short(sha: Any) -> str:
    return str(sha)[:7] if sha else "no commit"


def _change_ref(c: Any) -> dict:
    return {
        "change_event_id": getattr(c, "id", None), "source": getattr(c, "source", None),
        "sha": getattr(c, "sha", None), "field": getattr(c, "field", None),
        "previous": getattr(c, "previous", None), "current": getattr(c, "current", None),
        "at": c.at.isoformat() if getattr(c, "at", None) else None,
    }


def _action_fields(action: Action) -> set[str]:
    fields = {f.get("field") for f in action.args.get("fields") or []}
    return {f for f in fields | {action.args.get("field")} if f}


def _skip(name: str, action: Action, ctx: SafetyContext) -> GateDecision | None:
    """Hand-offs to humans and non-object targets have nothing for object guards to check."""
    if action.kind in HUMAN_HANDOFF_KINDS:
        return decision(name, ALLOW, f"{action.kind} hands the incident to a human; nothing changes in the mesh")
    if parse_ref(action.target) is None:
        return decision(name, ALLOW, f"target {action.target} is not a config object")
    return None


class HumanRecencyGuard:
    """An identified human changed the target recently: do not act over their head."""
    name = "human_recency"

    def __init__(self, config: SafetyConfig) -> None:
        self.hold = config.human_change_hold_minutes

    @staticmethod
    def principal(change: Any) -> str | None:
        if getattr(change, "actor_type", None) == HUMAN and getattr(change, "author", None):
            return str(change.author)
        merged_by = getattr(change, "merged_by", None)
        return str(merged_by) if looks_human(merged_by) else None

    def check(self, action: Action, ctx: SafetyContext) -> GateDecision:
        skipped = _skip(self.name, action, ctx)
        if skipped:
            return skipped
        for change in reversed(changes_to(ctx, action.target)):
            who = self.principal(change)
            if who is None:
                continue
            age = minutes_between(change.at, ctx.sim_now)
            detail = {
                "principal": who, "actor_type": HUMAN, "age_minutes": round(age, 1),
                "hold_minutes": self.hold, **_change_ref(change),
            }
            if age < self.hold:
                return decision(
                    self.name, REQUIRE_APPROVAL,
                    f"{action.kind} held: {who} changed {action.target} {_fmt_minutes(age)} ago "
                    f"({_short(change.sha)}, {change.field}) (rule: human change within {self.hold} min)",
                    {**detail, "error": RECENT_HUMAN_CHANGE},
                )
            return decision(
                self.name, ALLOW,
                f"last human change to {action.target} was {_fmt_minutes(age)} ago by {who}, outside the {self.hold} min hold",
                detail,
            )
        return decision(self.name, ALLOW, f"no change by an identified human to {action.target}",
                            {"hold_minutes": self.hold})


class EmergencyGuard:
    """A declared emergency change is still live on the target: a human decides."""
    name = "emergency"

    def check(self, action: Action, ctx: SafetyContext) -> GateDecision:
        skipped = _skip(self.name, action, ctx)
        if skipped:
            return skipped
        pattern = re.compile(ctx.emergency_pattern)
        live = latest_per_field(changes_to(ctx, action.target))
        found = []
        for fld, change in live.items():
            message = getattr(change, "message", None) or ""
            record = getattr(change, "change_record", None)
            if not (pattern.search(message) or getattr(change, "is_emergency", False) or record):
                continue
            found.append({
                **_change_ref(change), "author": getattr(change, "author", None), "message": message,
                "change_record": record, "touched_by_action": fld in _action_fields(action),
            })
        if not found:
            return decision(self.name, ALLOW, f"no live emergency change on {action.target}",
                                {"pattern": ctx.emergency_pattern})
        first = found[0]
        label = (first["message"].split(":")[0] if pattern.search(first["message"]) else first["change_record"]) \
            or "is_emergency"
        touched = [f["field"] for f in found if f["touched_by_action"]]
        kept = [f["field"] for f in found if not f["touched_by_action"]]
        scope = (f"this action reverts {', '.join(touched)}" if touched
                 else f"field-level patch leaves {', '.join(kept)} in place")
        return decision(
            self.name, REQUIRE_APPROVAL,
            f"{action.kind} held: {action.target} carries a declared emergency change ({label}, "
            f"{first['author']}, {_short(first['sha'])}); {scope}",
            {"pattern": ctx.emergency_pattern, "changes": found, "error": APPROVAL_MISSING},
        )


def _reconcilers(action: Action, ctx: SafetyContext) -> list[tuple[dict, dict]]:
    owners = owning_controllers(ctx, changes_to(ctx, action.target))
    return [(c, b) for c in owners if (b := reconcile_behaviour(c)) is not None]


def _contention(ctx: SafetyContext, action: Action, controller: dict) -> list[dict]:
    """Evidence that someone else already fought over this object: out-of-band edits and reverts."""
    app = controller.get("app") or controller.get("name")
    out = []
    for c in ctx.changes:
        if getattr(c, "at", None) is None or c.at > ctx.sim_now:
            continue
        raw = getattr(c, "raw", None) or {}
        same_app = not controller.get("app") or app in (raw.get("app"), raw.get("name"))
        if getattr(c, "source", None) == "gitops" and raw.get("controller") == controller.get("name") and same_app:
            out.append({"source": "gitops", "at": c.at.isoformat(), "event": raw.get("event"),
                        "revision": raw.get("revision"), "result": raw.get("result"),
                        "change_event_id": getattr(c, "id", None)})
        elif getattr(c, "source", None) == "k8s_audit" and parse_ref(action.target) and \
                getattr(c, "object_kind", None) and (str(c.object_kind).lower(), c.object_name) == parse_ref(action.target):
            out.append({"source": "k8s_audit", "at": c.at.isoformat(), "author": getattr(c, "author", None),
                        "field": getattr(c, "field", None), "current": getattr(c, "current", None),
                        "change_event_id": getattr(c, "id", None)})
    return out[-5:]


class SelfHealOwnershipGuard:
    """A reconciler owns the object: an out-of-band fix would be reverted and flap."""
    name = "self_heal_ownership"

    def check(self, action: Action, ctx: SafetyContext) -> GateDecision:
        skipped = _skip(self.name, action, ctx)
        if skipped:
            return skipped
        if ctx.via == "git_pr" or action.kind in GIT_PATH_KINDS:
            return decision(self.name, ALLOW, "Git path: the controller syncs the revert itself, nothing to fight",
                                {"via": "git_pr"})
        reconcilers = _reconcilers(action, ctx)
        if not reconcilers:
            names = [c.get("name") for c in ctx.controllers]
            return decision(self.name, ALLOW, f"no self-healing controller owns {action.target}",
                                {"controllers_seen": names})
        fighting = [(c, b) for c, b in reconcilers if active_deny_window(ctx, c) is None]
        if not fighting:
            c = reconcilers[0][0]
            return decision(
                self.name, ALLOW,
                f"{c.get('name')} owns {c.get('path')} but a deny sync window is active; see sync_window",
                {"controller": c.get("name"), "lifted_by": "sync_window"},
            )
        controller, behaviour = fighting[0]
        seconds = behaviour["reverts_within_seconds"]
        when = f"within {seconds} s" if behaviour["mode"] == "self_heal" else f"at its next reconcile (every {controller.get('interval')})"
        desired = action.args.get("to_value")
        git_value = action.args.get("from_value")
        return decision(
            self.name, REFUSE,
            f"{controller.get('name')} owns {controller.get('path')} and puts Git's value back {when}: "
            f"an out-of-band {action.kind} to {desired} would be reverted to {git_value} and flap. "
            f"Fix it in Git (revert PR) or escalate.",
            {
                "error": CONTROLLER_CONFLICT,
                "controller": controller.get("name"), "app": controller.get("app") or controller.get("name"),
                "path": controller.get("path"), "mode": behaviour["mode"],
                "reverts_within_seconds": seconds, "interval": controller.get("interval"),
                "backoff_seconds": behaviour["backoff_seconds"],
                "git_value": git_value, "proposed_value": desired,
                "predicted": f"reverted {when}" if seconds is not None else "reverted on next reconcile",
                "contention": _contention(ctx, action, controller),
                "alternatives": ["open_revert_pr", "escalate"],
            },
        )


class SyncWindowGuard:
    """A deny window pauses the controller: the fix holds, but only until the window ends."""
    name = "sync_window"

    def check(self, action: Action, ctx: SafetyContext) -> GateDecision:
        skipped = _skip(self.name, action, ctx)
        if skipped:
            return skipped
        if ctx.via == "git_pr" or action.kind in GIT_PATH_KINDS:
            return decision(self.name, ALLOW, "Git path: a sync window only delays the controller's sync")
        for controller, _ in _reconcilers(action, ctx):
            state = active_deny_window(ctx, controller)
            if state is None:
                continue
            until = state["until"].isoformat() if state["until"] else None
            return decision(
                self.name, REQUIRE_APPROVAL,
                f"{controller.get('name')} deny sync window is active"
                f"{' until ' + state['until'].strftime('%H:%M') if state['until'] else ''}: an out-of-band fix "
                f"holds only until the window closes, then Git's value returns; needs a human and a Git follow-up",
                {"controller": controller.get("name"), "until": until, "basis": state["basis"],
                 "window": state["window"], "error": APPROVAL_MISSING},
            )
        return decision(self.name, ALLOW, "no deny sync window affects this object")


class IdempotencyGuard:
    name = "idempotency"

    def check(self, action: Action, ctx: SafetyContext) -> GateDecision:
        cls = action.idempotency_class
        if cls is not IdempotencyClass.IDEMPOTENT or not action.reversible:
            return decision(
                self.name, REQUIRE_APPROVAL,
                f"{action.kind} is {cls.value}{'' if action.reversible else ', not reversible'}: {action.reversibility_note}",
                {"idempotency_class": cls.value, "reversible": action.reversible, "error": APPROVAL_MISSING},
            )
        return decision(self.name, ALLOW, f"{action.kind} is idempotent and reversible",
                            {"idempotency_class": cls.value, "reversible": True})


class BlastRadiusGuard:
    name = "blast_radius"

    def __init__(self, config: SafetyConfig) -> None:
        self.config = config

    def check(self, action: Action, ctx: SafetyContext) -> GateDecision:
        limit = self.config.max_auto_blast_radius
        if self.config.blast_rank(action.blast_radius) > self.config.blast_rank(limit):
            return decision(
                self.name, REQUIRE_APPROVAL,
                f"blast radius {action.blast_radius} is wider than {limit}, the most that runs without a human",
                {"blast_radius": action.blast_radius, "max_auto": limit, "error": APPROVAL_MISSING},
            )
        return decision(self.name, ALLOW, f"blast radius {action.blast_radius} is within {limit}",
                            {"blast_radius": action.blast_radius, "max_auto": limit})


class AutonomyGuard:
    """The incident's autonomy (L0 under the kill switch) against the action's required level."""
    name = "autonomy"

    def __init__(self, config: SafetyConfig) -> None:
        self.config = config

    def check(self, action: Action, ctx: SafetyContext) -> GateDecision:
        level = Autonomy.L0 if ctx.kill_switch else ctx.incident_autonomy
        detail = {"incident_autonomy": level.value, "required": action.required_autonomy.value,
                  "kill_switch": ctx.kill_switch}
        if action.kind in HUMAN_HANDOFF_KINDS:
            return decision(self.name, ALLOW, f"{action.kind} is allowed at every level", detail)
        if ctx.kill_switch:
            return decision(self.name, REFUSE, "kill switch is on: every incident is L0, observe only",
                                {**detail, "error": KILL_SWITCH_ON})
        if level is Autonomy.L0 and ctx.role == "agent":
            return decision(
                self.name, REFUSE,
                f"incident is at L0 (observe only): the agent may not act; a {' or '.join(self.config.approver_roles)} must",
                {**detail, "error": FORBIDDEN_ROLE},
            )
        if rank(action.required_autonomy) > rank(level):
            return decision(
                self.name, REQUIRE_APPROVAL,
                f"{action.kind} runs on its own from {action.required_autonomy.value}; incident is at {level.value}",
                {**detail, "error": APPROVAL_MISSING},
            )
        return decision(self.name, ALLOW,
                            f"incident at {level.value} covers {action.kind} (needs {action.required_autonomy.value})", detail)


class ActionBudgetGuard:
    """Platform-wide cap on executed actions per hour."""
    name = "action_budget"

    def __init__(self, config: SafetyConfig) -> None:
        self.limit = config.max_actions_per_hour

    def check(self, action: Action, ctx: SafetyContext) -> GateDecision:
        detail = {"actions_last_hour": ctx.actions_last_hour, "max_actions_per_hour": self.limit}
        if action.kind in HUMAN_HANDOFF_KINDS:
            return decision(self.name, ALLOW, f"{action.kind} does not count against the action budget", detail)
        if ctx.actions_last_hour >= self.limit:
            return decision(
                self.name, REFUSE,
                f"{ctx.actions_last_hour} actions ran in the last hour; the platform limit is {self.limit}",
                {**detail, "error": ACTION_BUDGET_EXHAUSTED},
            )
        return decision(self.name, ALLOW, f"{ctx.actions_last_hour} of {self.limit} actions used this hour", detail)


class ApprovalGuard:
    """Turns the collected holds into one question: is there a human approval for exactly this?"""
    name = "approval"

    def __init__(self, config: SafetyConfig) -> None:
        self.roles = config.approver_roles

    def check(self, action: Action, ctx: SafetyContext) -> GateDecision:
        holds = [d.guard for d in ctx.prior if d.verdict == REQUIRE_APPROVAL]
        if action.requires_approval and not holds:
            holds = ["plan"]
        if not holds:
            return decision(self.name, ALLOW, "no guard asked for approval", {"approved": False, "holds": []})
        who = " or ".join(self.roles)
        record = ctx.approval if ctx.approval and ctx.approval.action_id == action.id else None
        detail = {"holds": holds, "approver_roles": list(self.roles)}
        if record is None or record.state == "pending":
            return decision(self.name, REQUIRE_APPROVAL,
                                f"needs approval from {who} (held by {', '.join(holds)})",
                                {**detail, "approved": False, "error": APPROVAL_MISSING})
        if record.state in ("rejected", "timed_out"):
            return decision(self.name, REFUSE,
                                f"approval {record.state.replace('_', ' ')}"
                                f"{' by ' + record.approver if record.approver else ''}: {record.rationale or 'no reason given'}",
                                {**detail, "approved": False, "state": record.state, "error": APPROVAL_MISSING})
        if record.args_digest != args_digest(action.kind, action.target, action.args):
            return decision(self.name, REQUIRE_APPROVAL,
                                "the approval was for different args; changed args need a new approval",
                                {**detail, "approved": False, "error": APPROVAL_MISSING})
        if record.role not in self.roles:
            return decision(self.name, REQUIRE_APPROVAL,
                                f"approved by role {record.role}, which is not an approver role ({who})",
                                {**detail, "approved": False, "error": APPROVAL_MISSING})
        return decision(self.name, ALLOW,
                            f"approved by {record.approver} ({record.role}): {record.rationale}",
                            {**detail, "approved": True, "approver": record.approver})


GUARDS = {
    "human_recency": HumanRecencyGuard,
    "emergency": lambda config: EmergencyGuard(),
    "self_heal_ownership": lambda config: SelfHealOwnershipGuard(),
    "sync_window": lambda config: SyncWindowGuard(),
    "idempotency": lambda config: IdempotencyGuard(),
    "blast_radius": BlastRadiusGuard,
    "autonomy": AutonomyGuard,
    "action_budget": ActionBudgetGuard,
    "approval": ApprovalGuard,
}
