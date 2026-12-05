"""Decide and Remediate use cases (R4, R5, R15): plans, approvals, execute, escalate, resume, controls.

Every incident state change goes through Sagor's IncidentCommand (`transition` / `record`); this service
never touches the incidents table. Plans, approvals, idempotency keys, cluster state and the autonomy
policy live behind RemediationRepo (Ebratul's tables).

Execute follows CONTRACTS §7: field -> identifier -> idempotency -> role/approval -> state.
A refusal leaves the incident where it was and writes `action_refused` with the guard; a refused
request does not use up its idempotency key, so the same request succeeds once approved.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from sardar.domain.codec import to_jsonable
from sardar.domain.errors import (
    ApprovalMissing,
    ControllerConflict,
    DomainError,
    ForbiddenRole,
    InvalidTransition,
    KillSwitchOn,
    NotFound,
    RecentHumanChange,
    ValidationFailed,
)
from sardar.domain.events import DomainEvent
from sardar.domain.events import EventType as E
from sardar.domain.remediation.drift import CONTROLLER_REVERT, DIRECT_KINDS, fields_of, revert_due
from sardar.domain.remediation.ladder import LadderBuilder
from sardar.domain.remediation.model import (
    ALLOW,
    HUMAN_HANDOFF_KINDS,
    REFUSE,
    UNDO_PREFIX,
    Action,
    Autonomy,
    Plan,
)
from sardar.domain.remediation.policy import AutonomyPolicy, PolicyError
from sardar.domain.remediation.ports import (
    ApprovalRow,
    ClusterFactory,
    RemediationRepo,
    RunLookup,
    SafetyFeed,
    SafetySnapshot,
    StoredPlan,
    action_result_doc,
)
from sardar.domain.remediation.saga import GitPort, GitRevertSaga, SyncPort, Trace, new_saga, pr_spec
from sardar.domain.safety.chain import GateResult, SafetyChain
from sardar.domain.safety.config import SafetyConfig
from sardar.domain.safety.context import ApprovalRecord, SafetyContext, args_digest, owning_controllers
from sardar.domain.types import ActionCommand, ActionResult, Incident, Status

HUMAN_ROLES = frozenset({"sre", "platform", "service_owner", "manager"})
AGENT_ROLE = "agent"
EXECUTABLE_FROM = frozenset({Status.PLANNING, Status.AWAITING_APPROVAL, Status.EXECUTING})
ESCALATABLE_FROM = frozenset({Status.PLANNING, Status.AWAITING_APPROVAL, Status.EXECUTING, Status.VERIFYING})
# A human may stop from any working state, and roll back from ESCALATED too (an escalated incident can still
# have a fix in place, e.g. after a failed verification). RESOLVED is reopened instead.
STOPPABLE_FROM = ESCALATABLE_FROM | {Status.ESCALATED}


def in_effect(row: Any) -> bool:
    """An idempotency key whose step changed something and was not undone by a stop since."""
    r = row.result or {}
    return row.state == "done" and r.get("outcome") == "applied" and not r.get("undone") \
        and r.get("kind") not in HUMAN_HANDOFF_KINDS


class ActionBudgetExhausted(ApprovalMissing):
    """409 like APPROVAL_MISSING; its own code until CONTRACTS §7 lists one (asked of Sagor)."""
    code = "ACTION_BUDGET_EXHAUSTED"


_ERRORS: dict[str, type[DomainError]] = {
    "RECENT_HUMAN_CHANGE": RecentHumanChange,
    "APPROVAL_MISSING": ApprovalMissing,
    "CONTROLLER_CONFLICT": ControllerConflict,
    "KILL_SWITCH_ON": KillSwitchOn,
    "FORBIDDEN_ROLE": ForbiddenRole,
    "ACTION_BUDGET_EXHAUSTED": ActionBudgetExhausted,
}


def gate_error(result: GateResult) -> DomainError:
    cls = _ERRORS.get(result.error_code or "", ApprovalMissing)
    reasons = [d for d in result.decisions if d.verdict != ALLOW]
    detail = "; ".join(f"{d.guard}: {d.reason}" for d in reasons)
    return cls(result.message, detail=detail)


def plan_doc(stored: StoredPlan) -> dict:
    doc = to_jsonable(stored.plan)
    doc["primary_action_id"] = stored.primary_action_id
    doc["ladder"] = stored.ladder
    doc["sim_now"] = to_jsonable(stored.snapshot.run.sim_now)
    return doc


def plan_signature(plan: Plan) -> str:
    """Same kinds, targets and args = the same plan (for max_identical_plans)."""
    parts = sorted(args_digest(a.kind, a.target, a.args) for a in plan.actions if a.kind not in HUMAN_HANDOFF_KINDS)
    return ",".join(parts) or "handoff-only"


class RemediationService:
    def __init__(self, *, command: Any, store: Any, repo: RemediationRepo, feed: SafetyFeed, runs: RunLookup,
                 clusters: ClusterFactory, config: SafetyConfig, clock: Any, git: GitPort | None = None,
                 sync: SyncPort | None = None, mode: Callable[[], str] | None = None,
                 trace: Trace | None = None) -> None:
        self.command = command          # IncidentCommandService (Sagor)
        self.store = store              # AuditStore + IdGenerator (Sagor)
        self.repo = repo
        self.feed = feed
        self.runs = runs
        self.clusters = clusters
        self.config = config
        self.clock = clock
        self.chain = SafetyChain.from_config(config)
        self.git = git                  # R11 Git path (None: plans carry no open_revert_pr step)
        self.sync = sync
        self.mode = mode or (lambda: "simulated")   # adapters.yaml ports.remediation: simulated | git_pr
        self.trace = trace              # saga.<step> spans (R13), injected by the adapter wiring
        self._reverts_seen: set[str] = set()   # action ids whose controller revert is already recorded
        self._started = clock.now()            # the watchdog counts only time this process could have worked

    # ------------------------------------------------------------------ policy

    def policy(self) -> AutonomyPolicy:
        state = self.repo.load_policy() or {}
        p = AutonomyPolicy(self.config)
        if state.get("level"):
            p.level = Autonomy(state["level"])
        if "kill_switch" in state:
            p.kill_switch_on = bool(state["kill_switch"])
        p.incident_levels = {k: Autonomy(v) for k, v in (state.get("incident_levels") or {}).items()}
        p.per_action = {k: Autonomy(v) for k, v in (state.get("per_action") or {}).items()}
        p.history = list(state.get("history") or [])
        return p

    def _save_policy(self, p: AutonomyPolicy) -> None:
        self.repo.save_policy({
            "level": p.level.value, "kill_switch": p.kill_switch_on,
            "incident_levels": {k: v.value for k, v in p.incident_levels.items()},
            "per_action": {k: v.value for k, v in p.per_action.items()},
            "history": p.history[-200:],
        })

    def _platform_event(self, type_: str, actor: str, role: str, payload: dict) -> None:
        event = DomainEvent(id=self.store.next_id("event"), seq=None, entity_id="platform", entity_type="platform",
                            type=type_, actor=actor, role=role, ts=self.clock.now(), payload=to_jsonable(payload),
                            correlation_id=None)
        self.store.append([event])

    def set_autonomy(self, level: str, actor: str, role: str, reason: str, incident_id: str | None = None,
                     action_kind: str | None = None) -> dict:
        _require_reason(reason)
        p = self.policy()
        try:
            if action_kind:
                entry = p.set_action_level(action_kind, level, actor, role, reason, at=self.clock.now())
            else:
                if incident_id:
                    self.command.get(incident_id)
                entry = p.set_level(level, actor, role, reason, incident_id=incident_id, at=self.clock.now())
        except PolicyError as exc:
            raise _policy_error(exc) from None
        self._save_policy(p)
        if incident_id and not action_kind:
            self.command.record(incident_id, E.AUTONOMY_CHANGED, actor, role, entry)
        else:
            self._platform_event(E.AUTONOMY_CHANGED, actor, role, entry)
        return p.snapshot() | {"history": p.history[-50:]}

    def set_kill_switch(self, on: bool, actor: str, role: str, reason: str) -> dict:
        p = self.policy()
        try:
            entry = p.kill_switch(on, actor, role, reason, at=self.clock.now())
        except PolicyError as exc:
            raise _policy_error(exc) from None
        if entry is None:  # already in that state: nothing changed, nothing to record
            return p.snapshot() | {"history": p.history[-50:]}
        self._save_policy(p)
        self._platform_event(E.KILL_SWITCH_TOGGLED, actor, role, entry)
        return p.snapshot() | {"history": p.history[-50:]}

    def effective_autonomy(self, incident: Incident, p: AutonomyPolicy | None = None) -> Autonomy:
        p = p or self.policy()
        return p.autonomy_for(incident.id)

    # ------------------------------------------------------------------ gate

    def _ctx(self, snapshot: SafetySnapshot, incident: Incident, action: Action, *, actor: str, role: str,
             p: AutonomyPolicy | None = None, via: str = "apply") -> SafetyContext:
        p = p or self.policy()
        row = self.repo.approval(action.id)
        approval = None
        if row is not None:
            approval = ApprovalRecord(row.action_id, row.args_digest, row.state, row.approver, row.role,
                                      row.rationale, row.decided_at)
        return SafetyContext(
            sim_now=snapshot.run.sim_now,
            changes=snapshot.changes,
            controllers=snapshot.controllers if snapshot.controllers else self.config.controllers,
            sync_windows=snapshot.sync_windows,
            emergency_pattern=snapshot.emergency_pattern or self.config.emergency_pattern,
            incident_autonomy=self.effective_autonomy(incident, p),
            kill_switch=p.kill_switch_on,
            approval=approval,
            actions_last_hour=self.repo.applied_since(self.clock.now() - timedelta(hours=1)),
            actor=actor, role=role, via=via,
        )

    def gate(self, action: Action, snapshot: SafetySnapshot, incident: Incident, *, actor: str = "auto-agent",
             role: str = AGENT_ROLE) -> GateResult:
        """The safety chain for one action (also what Omi's agent asks before proposing a step)."""
        ctx = self._ctx(snapshot, incident, action, actor=actor, role=role)
        result = self.chain.evaluate(action, ctx)
        action.gate = list(result.decisions)
        action.requires_approval = result.requires_approval
        if result.approved:
            action.approval_state = "approved"
        elif result.requires_approval and action.approval_state == "not_required":
            action.approval_state = "pending"
        return result

    # ------------------------------------------------------------------ plans (Decide)

    def propose(self, incident_id: str, actor: str = "auto-agent", role: str = AGENT_ROLE,
                created_by: str = "rules", impact: Any = None) -> dict:
        incident = self.command.get(incident_id)
        if incident.attribution is None:
            raise ValidationFailed(f"{incident_id} has no attribution yet",
                                   detail="a plan is built from the attributed cause; attribute first")
        if incident.status is Status.ATTRIBUTED:
            incident = self.command.transition(incident_id, Status.PLANNING, "planning remediation", actor, role)
        if incident.status is not Status.PLANNING:
            raise InvalidTransition(f"Cannot plan {incident_id} in {incident.status.value}",
                                    detail=f"current status is {incident.status.value}; plans are made in PLANNING")

        run = self.runs.run(incident.run_id)
        snapshot = self.feed.snapshot(run)
        attempts = list(snapshot.remediation_attempts) + self._executed_attempts(incident_id)
        p = self.policy()
        plan_id = self.store.next_id("plan")
        ladder = LadderBuilder(self.config, p.required_for).build(
            incident.attribution, impact if impact is not None else incident.impact, plan_id=plan_id,
            incident_id=incident_id, created_at=self.clock.now(), created_by=created_by,
            previous_attempts=attempts, next_action_id=lambda: self.store.next_id("action"),
            service=incident.service, companion_fields=same_commit_fields(snapshot, incident.attribution),
            git=git_change(snapshot, incident.attribution) if self.git is not None else None,
        )
        plan = ladder.plan
        for action in plan.actions:
            self.gate(action, snapshot, incident, actor=actor, role=role)
        primary = _primary(plan, self.mode())
        stored = StoredPlan(plan, primary.id if primary else None, snapshot, ladder.as_dict())
        self.repo.save_plan(stored)
        self.command.record(incident_id, E.PLAN_PROPOSED, actor, role,
                            {"plan": plan_doc(stored), "id": plan.id, "primary_action_id": stored.primary_action_id})
        return self._route_primary(incident_id, stored, actor, role)

    def _route_primary(self, incident_id: str, stored: StoredPlan, actor: str, role: str) -> dict:
        """PLANNING -> AWAITING_APPROVAL | EXECUTING | ESCALATED, decided by the primary action's gate."""
        plan = stored.plan
        primary = next((a for a in plan.actions if a.id == stored.primary_action_id), None)
        if primary is None or primary.kind in HUMAN_HANDOFF_KINDS:
            reason = (primary.args.get("reason") if primary else None) or "no automatic step applies"
            self._escalate(incident_id, reason, actor, role, stored=stored)
            return {"plan": plan_doc(stored), "next": "escalated", "reason": reason}
        refusal = next((d for d in primary.gate if d.verdict == REFUSE), None)
        if refusal is not None:
            reason = f"{primary.kind} refused by {refusal.guard}: {refusal.reason}"
            self._escalate(incident_id, reason, actor, role, stored=stored, guard=refusal)
            return {"plan": plan_doc(stored), "next": "escalated", "reason": reason}
        if primary.kind == "open_revert_pr":
            return self._open_saga(incident_id, stored, primary, actor, role)
        if primary.requires_approval and primary.approval_state != "approved":
            self._request_approval(incident_id, stored, primary, actor, role)
            return {"plan": plan_doc(stored), "next": "awaiting_approval",
                    "reason": "; ".join(d.reason for d in primary.gate if d.verdict != ALLOW)}
        key = f"auto-{plan.id}-{primary.id}"
        self.command.transition(
            incident_id, Status.EXECUTING, f"{primary.kind} allowed by every guard", actor, role,
            outbox=[{"id": f"exec-{key}", "topic": "execute_action",
                     "payload": {"incident_id": incident_id, "plan_id": plan.id, "action_id": primary.id,
                                 "actor": actor, "role": role, "idempotency_key": key}}],
        )
        return {"plan": plan_doc(stored), "next": "executing", "idempotency_key": key}

    def _request_approval(self, incident_id: str, stored: StoredPlan, action: Action, actor: str, role: str,
                          transition: bool = True) -> None:
        now = self.clock.now()
        self.repo.save_approval(ApprovalRow(action.id, incident_id, stored.plan.id,
                                            args_digest(action.kind, action.target, action.args), "pending",
                                            "", "", "", now, None))
        holds = [d.guard for d in action.gate if d.verdict != ALLOW]
        payload = {"action_id": action.id, "plan_id": stored.plan.id, "kind": action.kind, "target": action.target,
                   "args": action.args, "holds": holds, "approver_roles": list(self.config.approver_roles),
                   "timeout_at": now + timedelta(minutes=self.config.approval_timeout_minutes),
                   "reasons": [d.reason for d in action.gate if d.verdict != ALLOW],
                   "reason": (f"held by {', '.join(holds)}" if holds else
                              "merging a revert PR needs a named human (L1 for R11)" if action.kind == "open_revert_pr"
                              else "a named human decides this step")}
        incident = self.command.get(incident_id)
        if transition and incident.status is Status.PLANNING:
            self.command.transition(incident_id, Status.AWAITING_APPROVAL,
                                    f"{action.kind} needs approval ({payload['reason']})", actor, role,
                                    extra_events=[(E.APPROVAL_REQUESTED, payload)])
        else:
            self.command.record(incident_id, E.APPROVAL_REQUESTED, actor, role, payload)

    def plans(self, incident_id: str) -> list[dict]:
        self.command.get(incident_id)
        out = []
        for stored in self.repo.plans_for(incident_id):
            doc = plan_doc(stored)
            for a in doc["actions"]:
                row = self.repo.approval(a["id"])
                if row is not None:
                    a["approval"] = to_jsonable(row)
            out.append(doc)
        return out

    def get_plan(self, plan_id: str) -> StoredPlan:
        stored = self.repo.get_plan(plan_id)
        if stored is None:
            raise NotFound(f"Plan {plan_id} not found", detail=f"no plan with id {plan_id!r}")
        return stored

    def edit(self, plan_id: str, changes: list[dict], rationale: str, actor: str, role: str) -> dict:
        """A human edit makes a new plan (edited_from) and is recorded as a correction (plan_edited)."""
        _require_reason(rationale)
        if role not in HUMAN_ROLES:
            raise ForbiddenRole(f"Role {role!r} may not edit a plan", detail="editing a plan is a human decision")
        old = self.get_plan(plan_id)
        incident = self.command.get(old.plan.incident_id)
        by_id = {a.id: a for a in old.plan.actions}
        unknown = [c.get("action_id") for c in changes if c.get("action_id") not in by_id]
        if unknown:
            raise NotFound(f"Action {unknown[0]} is not in {plan_id}", detail=f"plan {plan_id} has {sorted(by_id)}")
        new_id = self.store.next_id("plan")
        edits = {c["action_id"]: c for c in changes}
        actions, diff = [], []
        for a in old.plan.actions:
            change = edits.get(a.id, {})
            if change.get("remove"):
                diff.append({"action_id": a.id, "removed": True})
                continue
            args = {**a.args, **(change.get("args") or {})}
            new = dataclasses.replace(a, id=self.store.next_id("action"), plan_id=new_id, args=args,
                                      requires_approval=False, approval_state="not_required", gate=[])
            if args != a.args:
                diff.append({"action_id": a.id, "new_action_id": new.id, "before": a.args, "after": args})
            actions.append(new)
        if not diff:
            raise ValidationFailed("The edit changes nothing", detail="send new args or remove an action")
        plan = Plan(new_id, incident.id, actions, f"{actor} ({role})", plan_id, self.clock.now())
        for a in plan.actions:
            self.gate(a, old.snapshot, incident, actor=actor, role=role)
        primary = _primary(plan, self.mode())
        stored = StoredPlan(plan, primary.id if primary else None, old.snapshot, {**old.ladder, "edited": diff})
        self.repo.save_plan(stored)
        self.command.record(incident.id, E.PLAN_EDITED, actor, role,
                            {"from": plan_id, "to": new_id, "diff": diff, "rationale": rationale,
                             "correction": True})
        self.command.record(incident.id, E.PLAN_PROPOSED, actor, role,
                            {"plan": plan_doc(stored), "id": new_id, "primary_action_id": stored.primary_action_id})
        incident = self.command.get(incident.id)
        if primary is not None and primary.requires_approval and primary.approval_state != "approved" \
                and incident.status in (Status.PLANNING, Status.AWAITING_APPROVAL):
            self._request_approval(incident.id, stored, primary, actor, role)
        return plan_doc(stored)

    # ------------------------------------------------------------------ approvals

    def decide(self, incident_id: str, action_id: str, decision: str, rationale: str, actor: str, role: str) -> dict:
        _require_reason(rationale)
        if role not in self.config.approver_roles:
            raise ForbiddenRole(f"Role {role!r} may not {decision} actions",
                                detail=f"requires role {' or '.join(self.config.approver_roles)}")
        incident = self.command.get(incident_id)
        stored, action = self._find_action(incident_id, action_id)
        now = self.clock.now()
        payload = {"action_id": action_id, "plan_id": stored.plan.id, "approver": actor, "role": role,
                   "rationale": rationale, "args": action.args}
        if decision == "approve":
            self.repo.save_approval(ApprovalRow(action_id, incident_id, stored.plan.id,
                                                args_digest(action.kind, action.target, action.args), "approved",
                                                actor, role, rationale, self._requested_at(action_id, now), now))
            action.approval_state = "approved"
            self.repo.update_action(stored.plan.id, action)
            self.command.record(incident_id, E.APPROVAL_GRANTED, actor, role, payload)
        elif decision == "reject":
            self._close_approval(action_id, incident_id, stored, action, "rejected", actor, role, rationale, now)
            self._compensate_saga(incident_id, action, f"approval rejected by {actor}: {rationale}", actor, role,
                                  stored)
            if incident.status is Status.AWAITING_APPROVAL:
                self.command.transition(incident_id, Status.NEEDS_REVIEW, f"{action.kind} rejected: {rationale}",
                                        actor, role, extra_events=[(E.APPROVAL_REJECTED, payload)])
            else:
                self.command.record(incident_id, E.APPROVAL_REJECTED, actor, role, payload)
        elif decision == "escalate":
            self._close_approval(action_id, incident_id, stored, action, "rejected", actor, role, rationale, now)
            self._compensate_saga(incident_id, action, f"escalated by {actor}: {rationale}", actor, role, stored)
            self._escalate(incident_id, f"escalated by {actor}: {rationale}", actor, role, stored=stored)
        else:
            raise ValidationFailed(f"Unknown decision {decision!r}", detail="decision must be approve | reject | escalate")
        return {"incident": to_jsonable(self.command.get(incident_id)), "approval": to_jsonable(self.repo.approval(action_id))}

    def _requested_at(self, action_id: str, default: datetime) -> datetime:
        row = self.repo.approval(action_id)
        return row.requested_at if row else default

    def _close_approval(self, action_id, incident_id, stored, action, state, actor, role, rationale, now) -> None:
        self.repo.save_approval(ApprovalRow(action_id, incident_id, stored.plan.id,
                                            args_digest(action.kind, action.target, action.args), state,
                                            actor, role, rationale, self._requested_at(action_id, now), now))
        action.approval_state = state
        self.repo.update_action(stored.plan.id, action)

    def _stale(self, row: ApprovalRow) -> str | None:
        """Why a pending approval no longer asks anything of a person, or None while it still does.
        A newer plan replaces the old one's steps, and a resolved incident has nothing left to approve."""
        incident = self.command.get(row.incident_id)
        if incident.status is Status.RESOLVED:
            return f"{row.incident_id} is resolved"
        plans = self.repo.plans_for(row.incident_id)
        if plans and plans[-1].plan.id != row.plan_id:
            return f"{row.plan_id} was replaced by {plans[-1].plan.id}"
        return None

    def pending_approvals(self) -> list[dict]:
        out = []
        for row in self.repo.approvals("pending"):
            if self._stale(row):
                continue
            stored = self.repo.get_plan(row.plan_id)
            action = next((a for a in stored.plan.actions if a.id == row.action_id), None) if stored else None
            out.append({**to_jsonable(row),
                        "timeout_at": to_jsonable(row.requested_at + timedelta(minutes=self.config.approval_timeout_minutes)),
                        "action": to_jsonable(action) if action else None})
        return out

    def check_timeouts(self, now: datetime | None = None) -> list[str]:
        """Worker tick (Sagor): pending approvals past the timeout escalate. Never auto-approve."""
        now = now or self.clock.now()
        limit = timedelta(minutes=self.config.approval_timeout_minutes)
        timed_out = []
        for row in self.repo.approvals("pending"):
            if row.requested_at + limit > now:
                continue
            stored, action = self._find_action(row.incident_id, row.action_id)
            self._close_approval(row.action_id, row.incident_id, stored, action, "timed_out", "auto-agent",
                                 AGENT_ROLE, "approval timed out", now)
            # an open revert PR nobody approved is closed and its branch deleted, as on reject or escalate
            self._compensate_saga(row.incident_id, action, f"approval timed out after "
                                  f"{self.config.approval_timeout_minutes} min", "auto-agent", AGENT_ROLE, stored)
            payload = {"action_id": row.action_id, "plan_id": row.plan_id, "requested_at": row.requested_at,
                       "timeout_minutes": self.config.approval_timeout_minutes,
                       "on_timeout": self.config.approval_on_timeout}
            incident = self.command.get(row.incident_id)
            stale = self._stale(row)
            if stale:
                payload["stale"] = stale
            # Only a question still open escalates: an old plan's step timing out must not escalate the live plan.
            if incident.status in ESCALATABLE_FROM and not stale:
                self._escalate(row.incident_id, f"approval for {row.action_id} timed out after "
                               f"{self.config.approval_timeout_minutes} min", "auto-agent", AGENT_ROLE,
                               stored=stored, first=(E.APPROVAL_TIMED_OUT, payload))
            else:
                self.command.record(row.incident_id, E.APPROVAL_TIMED_OUT, "auto-agent", AGENT_ROLE, payload)
            timed_out.append(row.action_id)
        return timed_out

    def check_controller_reverts(self, now: datetime | None = None, lookback: timedelta = timedelta(days=1)) -> list[str]:
        """Worker tick: a direct fix on a controller-owned object (allowed only while a deny window held the
        controller) is put back to Git's value once the controller may sync again. The write is replayed as
        the controller's, and `action_failed` with reason `controller_revert` is recorded once per action
        (platform alert #3). An open incident is escalated: Git still holds the bad value."""
        now = now or self.clock.now()
        reverted = []
        for key in self.repo.applied_keys(now - lookback):
            doc = key.result or {}
            if doc.get("kind") not in DIRECT_KINDS or not doc.get("plan_id") or doc.get("undone"):
                continue
            if key.action_id in self._reverts_seen:
                continue
            stored = self.repo.get_plan(doc["plan_id"])
            action = next((a for a in stored.plan.actions if a.id == key.action_id), None) if stored else None
            if action is None:
                continue
            snap = stored.snapshot
            ctx = SafetyContext(sim_now=snap.run.sim_now, changes=snap.changes,
                                controllers=snap.controllers if snap.controllers else self.config.controllers,
                                sync_windows=snap.sync_windows)
            due = revert_due(ctx, action, key.created_at, now)
            if due is None:
                continue
            # the history is read only once a revert is due, and an action handled once is never read again
            if self._revert_recorded(key.incident_id, action.id):
                self._reverts_seen.add(action.id)
                continue
            cluster = self.clusters.for_run(snap)
            ref, fields = action.args["object_ref"], fields_of(action)
            if any(str(cluster.current(ref, f["field"])) != str(f["to_value"]) for f in fields):
                continue   # someone changed it since: nothing of ours for the controller to revert
            written = cluster.write_from_git(ref, {f["field"]: f["from_value"] for f in fields},
                                             "self-heal", due["controller"])
            changed = ", ".join(f"{w['field']} {w['before']} -> {w['after']}" for w in written)
            message = (f"{due['how']}: {ref} {changed}. The out-of-band {action.kind} held only while the "
                       f"controller was paused; fix it in Git (revert PR)")
            payload = {"action_id": action.id, "plan_id": stored.plan.id, "kind": action.kind, "target": action.target,
                       "reason": CONTROLLER_REVERT, "controller": due["controller"], "app": due["app"],
                       "path": due["path"], "mode": due["mode"], "run_clock": due["run_clock"], "reverted": written,
                       "message": message, "alternatives": ["open_revert_pr", "escalate"]}
            incident = self.command.get(key.incident_id)
            if incident.status in ESCALATABLE_FROM:
                self._escalate(incident.id, f"{due['controller']} reverted {action.kind} on {ref}: Git still holds "
                               f"the bad value", "auto-agent", AGENT_ROLE, stored=stored, first=(E.ACTION_FAILED, payload))
            else:
                self.command.record(incident.id, E.ACTION_FAILED, "auto-agent", AGENT_ROLE, payload)
            self._reverts_seen.add(action.id)
            reverted.append(action.id)
        return reverted

    def _revert_recorded(self, incident_id: str, action_id: str) -> bool:
        return any(e.type == E.ACTION_FAILED and (e.payload or {}).get("reason") == CONTROLLER_REVERT
                   and (e.payload or {}).get("action_id") == action_id for e in self.store.history(incident_id))

    # ------------------------------------------------------------------ execute (R5)

    def execute(self, cmd: ActionCommand, *, kind: str | None = None, target: str | None = None) -> dict:
        if cmd.role not in HUMAN_ROLES | {AGENT_ROLE}:
            raise ValidationFailed(f"Unknown role {cmd.role!r}",
                                   detail=f"role must be one of {sorted(HUMAN_ROLES | {AGENT_ROLE})}")
        # 2. identifiers
        incident = self.command.get(cmd.incident_id)
        stored = self.get_plan(cmd.plan_id)
        if stored.plan.incident_id != incident.id:
            raise NotFound(f"Plan {cmd.plan_id} not found for {incident.id}",
                           detail=f"plan {cmd.plan_id} belongs to {stored.plan.incident_id}")
        action = next((a for a in stored.plan.actions if a.id == cmd.action_id), None)
        if action is None:
            raise NotFound(f"Action {cmd.action_id} not found in {cmd.plan_id}",
                           detail=f"plan {cmd.plan_id} has {[a.id for a in stored.plan.actions]}")
        if (kind and kind != action.kind) or (target and target != action.target):
            raise ValidationFailed(f"{cmd.action_id} is {action.kind} on {action.target}",
                                   detail=f"request said {kind} on {target}; the stored action is never substituted")
        # 3. idempotency
        replay = self._replay(cmd)
        if replay is not None:
            return replay
        # 4. kill switch / role / approval
        result = self.gate(action, stored.snapshot, incident, actor=cmd.actor, role=cmd.role)
        if cmd.dry_run:
            if action.kind == "open_revert_pr" and self.git is not None:
                self.git.ensure(stored.snapshot)
                patch = self.git.preview(stored.snapshot.run.id, pr_spec(action))
                return {"outcome": "dry_run", "gate": result.as_dict(),
                        "result": {"action_id": action.id, "outcome": "dry_run", "before": {}, "after": {},
                                   "message": f"would open {action.args['branch']} with this patch",
                                   "diff": patch["diff"]}}
            preview = self.clusters.for_run(stored.snapshot).apply(action, cmd.idempotency_key, True) \
                if action.kind not in HUMAN_HANDOFF_KINDS else None
            return {"outcome": "dry_run", "gate": result.as_dict(),
                    "result": action_result_doc(preview) if preview else None}
        saga = self.repo.saga_for_action(action.id) if action.kind == "open_revert_pr" else None
        if action.kind == "open_revert_pr" and (saga is None or saga["status"] == "compensated"):
            return self._start_saga_by_hand(cmd, incident, stored, action, result)
        if saga is not None and saga["status"] == "waiting_approval":
            row = self.repo.approval(action.id)
            if row is None or row.state != "approved" or \
                    row.args_digest != args_digest(action.kind, action.target, action.args):
                self.command.record(incident.id, E.ACTION_REFUSED, cmd.actor, cmd.role, {
                    "action_id": action.id, "plan_id": stored.plan.id, "kind": action.kind, "target": action.target,
                    "idempotency_key": cmd.idempotency_key, "guard": "approval", "error": "APPROVAL_MISSING",
                    "message": "merging the revert PR needs a named human approval", "status": incident.status.value,
                })
                raise ApprovalMissing("Merging the revert PR needs an approval",
                                      detail=f"approve {action.id} first ({' or '.join(self.config.approver_roles)})")
        if result.verdict != ALLOW:
            blocking = result.refused_by or (result.holds[0] if result.holds else None)
            self.command.record(incident.id, E.ACTION_REFUSED, cmd.actor, cmd.role, {
                "action_id": action.id, "plan_id": stored.plan.id, "kind": action.kind, "target": action.target,
                "idempotency_key": cmd.idempotency_key, "guard": blocking.guard if blocking else "approval",
                "error": result.error_code, "message": result.message, "gate": result.as_dict()["decisions"],
                "status": incident.status.value,
            })
            raise gate_error(result)
        # 5. state
        allowed_from = ESCALATABLE_FROM if action.kind in HUMAN_HANDOFF_KINDS else EXECUTABLE_FROM
        if incident.status not in allowed_from:
            raise InvalidTransition(f"Cannot run {action.kind} while {incident.id} is {incident.status.value}",
                                    detail=f"current status is {incident.status.value}; actions run from "
                                           f"{', '.join(sorted(s.value for s in allowed_from))}")
        if not self.repo.claim_key(cmd.idempotency_key, action.id, incident.id, self.clock.now()):
            replay = self._replay(cmd, wait=True)
            if replay is not None:
                return replay
            raise ValidationFailed("Idempotency key is in use", detail="another request with this key is running")
        try:
            return self._apply(cmd, incident, stored, action)
        except BaseException:
            if (row := self.repo.get_key(cmd.idempotency_key)) is not None and row.state == "claimed":
                self.repo.release_key(cmd.idempotency_key)
            raise

    def _replay(self, cmd: ActionCommand, wait: bool = False) -> dict | None:
        row = self.repo.get_key(cmd.idempotency_key)
        if row is None or row.state != "done":
            return None
        if row.action_id != cmd.action_id:
            raise ValidationFailed(f"Idempotency key {cmd.idempotency_key!r} was used for {row.action_id}",
                                   detail="a key names one action; use a new key for a different action")
        self.command.record(row.incident_id, E.ACTION_REPLAYED, cmd.actor, cmd.role, {
            "action_id": row.action_id, "idempotency_key": cmd.idempotency_key,
            "original_event_id": row.first_event_id, "original": row.result,
        })
        return {"outcome": "replayed", "original": row.result, "original_event_id": row.first_event_id,
                "message": "Replayed, no additional effect"}

    def _apply(self, cmd: ActionCommand, incident: Incident, stored: StoredPlan, action: Action) -> dict:
        if action.kind in HUMAN_HANDOFF_KINDS:
            reason = action.args.get("reason") or action.args.get("question") or "escalated by plan"
            # as with an escalate on the approval: a revert PR nobody merged yet is closed, never left open.
            # A merged one stays (it is the fix in place); rolling it back is the explicit Stop and roll back.
            for saga in self.repo.sagas_for(incident.id) if hasattr(self.repo, "sagas_for") else []:
                if saga["status"] in ("compensated", "done") or _merged(saga):
                    continue
                st, act = self._find_action(incident.id, saga["action_id"])
                self._compensate_saga(incident.id, act, f"escalated by {cmd.actor}: {reason}", cmd.actor, cmd.role, st)
            self._escalate(incident.id, reason, cmd.actor, cmd.role, stored=stored)
            result = ActionResult(action.id, "applied", {"status": incident.status.value},
                                  {"status": Status.ESCALATED.value}, f"incident escalated: {reason}", None)
            self.repo.finish_key(cmd.idempotency_key, action_result_doc(result), self._last_event_id(incident.id))
            return {"outcome": "applied", "result": action_result_doc(result)}

        if action.kind == "open_revert_pr":
            return self._finish_saga(cmd, incident, stored, action)
        cluster = self.clusters.for_run(stored.snapshot)
        result: ActionResult = cluster.apply(action, cmd.idempotency_key, False)
        doc = {**action_result_doc(result), "idempotency_key": cmd.idempotency_key, "plan_id": stored.plan.id,
               "kind": action.kind, "target": action.target, "args": action.args, "actor": cmd.actor,
               "role": cmd.role, "at": self.clock.now()}
        if result.outcome != "applied":
            self.command.record(incident.id, E.ACTION_FAILED, cmd.actor, cmd.role, doc)
            self.repo.finish_key(cmd.idempotency_key, to_jsonable(doc), self._last_event_id(incident.id))
            self._escalate(incident.id, f"{action.kind} failed: {result.message}", cmd.actor, cmd.role, stored=stored)
            return {"outcome": "failed", "result": to_jsonable(doc)}

        incident = self.command.get(incident.id)
        if incident.status not in EXECUTABLE_FROM:
            # a human stopped the incident while this write ran: record what reached the mesh, move nothing,
            # so the stop holds and a second Stop and roll back can take this change back too
            doc["message"] = f"{result.message} (finished after the incident was stopped; left {incident.status.value})"
            self.command.record(incident.id, E.ACTION_EXECUTED, cmd.actor, cmd.role, doc)
            first_event = self._last_event_id(incident.id)
            self.repo.finish_key(cmd.idempotency_key, to_jsonable(doc), first_event)
            return {"outcome": "applied", "result": to_jsonable(doc), "event_id": first_event, "stopped": True}

        if incident.status is not Status.EXECUTING:
            self.command.transition(incident.id, Status.EXECUTING, f"{action.kind} approved and running",
                                    cmd.actor, cmd.role)
        self.command.record(incident.id, E.ACTION_EXECUTED, cmd.actor, cmd.role, doc)
        first_event = self._last_event_id(incident.id)
        self.repo.finish_key(cmd.idempotency_key, to_jsonable(doc), first_event)
        self.command.transition(incident.id, Status.VERIFYING, f"{action.kind} applied; verifying recovery",
                                cmd.actor, cmd.role,
                                outbox=[{"id": f"verify-{cmd.idempotency_key}", "topic": "verify",
                                         "payload": {"incident_id": incident.id, "plan_id": stored.plan.id}}])
        return {"outcome": "applied", "result": to_jsonable(doc), "event_id": first_event}

    def handle_execute_job(self, payload: dict) -> dict:
        """Outbox job `execute_action` (Sagor's worker): the automatic path after an all-allow plan."""
        cmd = ActionCommand(payload["incident_id"], payload["plan_id"], payload["action_id"],
                            payload.get("actor", "auto-agent"), payload.get("role", AGENT_ROLE),
                            payload["idempotency_key"])
        row = self.repo.get_key(cmd.idempotency_key)
        if row is None or row.state != "done":     # a finished key still replays (redelivery is not stale)
            stale = self._stale_job(cmd)
            if stale:
                return {"outcome": "skipped", "reason": stale}
        try:
            return self.execute(cmd)
        except DomainError as exc:          # refused at run time (kill switch flipped since planning, ...)
            incident = self.command.get(cmd.incident_id)
            if incident.status in ESCALATABLE_FROM:
                self._escalate(cmd.incident_id, f"automatic step stopped: {exc.message}", cmd.actor, cmd.role)
            return {"outcome": "refused", "error": exc.code, "message": exc.message}

    def _stale_job(self, cmd: ActionCommand) -> str | None:
        """Why a queued step must not run any more, or None. Approved steps may run from any executable state, as
        before; what is new: a step whose incident was stopped or escalated after its plan was made (a human took
        over, and resume does not bring old queued jobs back), or whose plan was replaced, is not run."""
        incident = self.command.get(cmd.incident_id)
        if incident.status not in EXECUTABLE_FROM:
            return f"{incident.id} is {incident.status.value}: the queued step is not run"
        plans = self.repo.plans_for(incident.id)
        if plans and plans[-1].plan.id != cmd.plan_id:
            return f"{cmd.plan_id} was replaced by {plans[-1].plan.id}: the queued step is not run"
        history = self.store.history(incident.id) if hasattr(self.store, "history") else []
        made = next((i for i, e in enumerate(history) if e.type in (E.PLAN_PROPOSED, E.PLAN_EDITED)
                     and _plan_id_of(e.payload) == cmd.plan_id), None)
        if made is not None and any(e.type == E.INCIDENT_ESCALATED for e in history[made + 1:]):
            return (f"{incident.id} was stopped or escalated after {cmd.plan_id} was made: the queued step is not "
                    f"run; a human runs steps by hand or plans again")
        return None

    # ------------------------------------------------------------------ stop / roll back / watchdog

    def stop(self, incident_id: str, reason: str, roll_back: bool, actor: str, role: str) -> dict:
        """A human stops the remediation now: ESCALATED first (no step can start after this), pending approvals
        closed, a revert PR nobody merged closed. With `roll_back`, every step still in effect is undone,
        newest first, and a merged revert PR is reverted in Git and resynced. Nothing is deleted: each undo is
        a `saga_compensated` event and the history keeps the original step. Resume (back to PLANNING) and a
        new plan is the restart."""
        _require_reason(reason)
        if role not in HUMAN_ROLES:
            raise ForbiddenRole(f"Role {role!r} may not stop an incident",
                                detail="stopping is a human decision; the agent escalates instead")
        if roll_back and role not in self.config.approver_roles:
            raise ForbiddenRole(f"Role {role!r} may not roll back",
                                detail=f"rolling back changes the mesh: requires role "
                                       f"{' or '.join(self.config.approver_roles)}; any human role may stop "
                                       f"without rolling back")
        incident = self.command.get(incident_id)
        if incident.status not in STOPPABLE_FROM:
            raise InvalidTransition(f"Cannot stop {incident_id} while it is {incident.status.value}",
                                    detail=f"stop works in {', '.join(sorted(s.value for s in STOPPABLE_FROM))}; "
                                           f"a resolved incident is reopened instead")
        if roll_back and self.policy().kill_switch_on:
            raise KillSwitchOn("Kill switch is on: nothing is rolled back",
                               detail="stop without roll back still works; platform or sre turns the kill switch "
                                      "off to roll back")
        why = f"stopped by {actor}: {reason.strip()}"
        now = self.clock.now()
        plans = self.repo.plans_for(incident_id)
        latest = plans[-1] if plans else None
        live = [k for k in self.repo.keys_for(incident_id) if in_effect(k)]
        sagas = [sg for sg in (self.repo.sagas_for(incident_id) if hasattr(self.repo, "sagas_for") else [])
                 if sg["status"] not in ("compensated", "done")]
        if incident.status is Status.ESCALATED and not roll_back:
            raise ValidationFailed(f"{incident_id} is already stopped (ESCALATED)",
                                   detail="nothing more to stop; choose roll back to undo the steps still in "
                                          "effect, or resume to plan again")
        if incident.status is Status.ESCALATED and not live and not sagas:
            raise ValidationFailed(f"{incident_id} has nothing to roll back",
                                   detail="no executed step is still in effect and no revert PR is open")

        # 1. freeze: from here no step starts (execute needs PLANNING/AWAITING_APPROVAL/EXECUTING)
        if incident.status in ESCALATABLE_FROM:
            self._escalate(incident_id, why, actor, role, stored=latest,
                           extra={"stopped": {"by": actor, "role": role, "roll_back": roll_back,
                                              "from_status": incident.status.value}})

        # 2. questions nobody has to answer any more leave the queue (and their timeout no longer fires)
        closed = []
        for row in self.repo.approvals("pending"):
            if row.incident_id != incident_id:
                continue
            st, act = self._find_action(incident_id, row.action_id)
            self._close_approval(row.action_id, incident_id, st, act, "rejected", actor, role, why, now)
            self.command.record(incident_id, E.APPROVAL_REJECTED, actor, role, {
                "action_id": row.action_id, "plan_id": row.plan_id, "approver": actor, "role": role,
                "rationale": why, "args": act.args, "stopped": True})
            closed.append(row.action_id)

        # 3. revert PRs: an unmerged one is always closed; a merged one only on roll back
        compensated, kept = [], []
        for saga in sagas:
            if _merged(saga) and not roll_back:
                kept.append({"saga_id": saga["id"], "action_id": saga["action_id"],
                             "note": "merged revert PR left in place: roll back was not asked"})
                continue
            st, act = self._find_action(incident_id, saga["action_id"])
            self._compensate_saga(incident_id, act, why, actor, role, st)
            compensated.append({"saga_id": saga["id"], "action_id": saga["action_id"], "merged": _merged(saga)})

        # 4. roll back: undo each direct step still in effect, newest first
        undone, failed, nothing = [], [], []
        if roll_back:
            for key in reversed(live):
                r = key.result or {}
                if r.get("kind") == "open_revert_pr":
                    continue                      # Git path: handled by the saga compensation above
                try:
                    st, act = self._find_action(incident_id, key.action_id)
                except NotFound:
                    failed.append({"action_id": key.action_id, "message": "the step's plan is gone"})
                    continue
                if not act.undo:
                    nothing.append({"action_id": act.id, "kind": act.kind,
                                    "message": f"{act.kind} has nothing to undo ({act.reversibility_note})"})
                    continue
                try:
                    res = self.clusters.for_run(st.snapshot).undo(act, UNDO_PREFIX + key.key)
                except Exception as exc:  # noqa: BLE001 - record it and keep undoing the rest
                    res = ActionResult(act.id, "failed", {}, {}, f"undo raised: {exc}", None)
                ok = res.outcome == "applied"
                detail = action_result_doc(res)
                self.command.record(incident_id, E.SAGA_COMPENSATED, actor, role, {
                    "saga_id": None, "direct": True, "action_id": act.id, "plan_id": st.plan.id, "kind": act.kind,
                    "target": act.target, "reason": why, "idempotency_key": key.key,
                    "compensations": [{"step": "apply", "compensation": "undo", "ok": ok, "detail": detail}]})
                if ok:
                    self.repo.finish_key(key.key, to_jsonable({**r, "undone": {
                        "at": now, "by": actor, "role": role, "reason": why, "result": detail}}), key.first_event_id)
                    undone.append({"action_id": act.id, "kind": act.kind, "message": res.message})
                else:
                    failed.append({"action_id": act.id, "kind": act.kind, "message": res.message})
        return {"incident": to_jsonable(self.command.get(incident_id)), "stopped": True, "roll_back": roll_back,
                "approvals_closed": closed, "prs_compensated": compensated, "prs_kept": kept,
                "undone": undone, "undo_failed": failed, "nothing_to_undo": nothing}

    def check_stuck(self, now: datetime | None = None) -> list[str]:
        """Worker tick: an incident left in EXECUTING or VERIFYING past the watchdog limit has a step that never
        finished (worker down, job dead-lettered). It is escalated to a human with the evidence bundle; nothing
        is undone here. A merged revert PR a deny sync window holds is waiting on purpose, not stuck."""
        if not hasattr(self.store, "list_incidents"):
            return []
        now = now or self.clock.now()
        limits = ((Status.EXECUTING, self.config.stuck_executing_minutes,
                   "the step was queued but never finished"),
                  (Status.VERIFYING, self.config.stuck_verifying_minutes,
                   "the step ran but verification never finished"))
        escalated = []
        for status, minutes, what in limits:
            if minutes <= 0:
                continue
            for incident in self.store.list_incidents(status=status.value):
                entered = self._entered(incident.id, status)
                if entered is None:
                    continue
                # A worker that was down cannot have run the job: count from its start, so a restarted worker
                # first runs the queued step (hooks tick before the first job) instead of escalating it.
                since = max(entered, self._started)
                if now - since < timedelta(minutes=minutes):
                    continue
                if status is Status.EXECUTING and any(
                        sg["status"] == "waiting_sync" for sg in self.repo.sagas_for(incident.id)):
                    continue
                waited = int((now - entered).total_seconds() // 60)
                reason = (f"stuck in {status.value} for {waited} min (limit {minutes} min): {what}; the worker may "
                          f"be down or the job dead-lettered. Nothing was undone: stop and roll back, or resume, "
                          f"is a human decision")
                plans = self.repo.plans_for(incident.id)
                self._escalate(incident.id, reason, "auto-agent", AGENT_ROLE, stored=plans[-1] if plans else None,
                               extra={"stuck": {"status": status.value, "since": entered, "minutes": waited,
                                                "limit_minutes": minutes}})
                escalated.append(incident.id)
        return escalated

    def _entered(self, incident_id: str, status: Status) -> datetime | None:
        """When the incident last moved into `status` (its status_changed event)."""
        for e in reversed(self.store.history(incident_id)):
            if e.type == E.STATUS_CHANGED and (e.payload or {}).get("to") == status.value:
                return e.ts
        return None

    # ------------------------------------------------------------------ Git saga (R11)

    def _saga_runner(self, incident_id: str, actor: str, role: str) -> GitRevertSaga:
        if self.git is None or self.sync is None:
            raise ValidationFailed("The Git path is not configured", detail="no GitPort / controller wired")

        def emit(type_: str, payload: dict) -> None:
            self.command.record(incident_id, type_, actor, role, payload)

        return GitRevertSaga(self.git, self.sync, emit, self.clock.now, self.trace)

    def sagas(self, incident_id: str) -> list[dict]:
        self.command.get(incident_id)
        out = []
        for saga in self.repo.sagas_for(incident_id):
            log = self.git.log(saga["run_id"], 12) if self.git is not None else []
            out.append({**saga, "git_log": log})
        return out

    def _open_saga(self, incident_id: str, stored: StoredPlan, action: Action, actor: str, role: str) -> dict:
        """safety chain -> PR -> CI (a proposal: nothing reaches the cluster), then wait for a human merge."""
        existing = self.repo.saga_for_action(action.id)
        if existing is not None and existing["status"] != "compensated":
            return {"plan": plan_doc(stored), "next": "awaiting_approval", "saga": existing,
                    "reason": "the revert PR is already open"}
        runner = self._saga_runner(incident_id, actor, role)
        saga = new_saga(f"SAGA-{action.id}", incident_id, stored.plan.id, action.id, stored.snapshot.run.id)
        gate = {"verdict": "allow" if all(d.verdict == ALLOW for d in action.gate) else "require_approval",
                "decisions": [to_jsonable(d) for d in action.gate]}
        runner.open(saga, action, stored.snapshot, gate)
        self.repo.save_saga(saga, self.clock.now())
        if saga["status"] == "compensated":
            reason = f"revert PR stopped and compensated: {saga.get('reason')}"
            self._escalate(incident_id, reason, actor, role, stored=stored)
            return {"plan": plan_doc(stored), "next": "escalated", "reason": reason, "saga": saga}
        action.requires_approval = True
        action.approval_state = "pending"
        self.repo.update_action(stored.plan.id, action)
        self._request_approval(incident_id, stored, action, actor, role)
        holds = [d.guard for d in action.gate if d.verdict != ALLOW]
        reason = (f"revert PR {saga['pr']['branch']} opened and CI passed; merging needs a named human"
                  + (f" (also held by {', '.join(holds)})" if holds else ""))
        return {"plan": plan_doc(stored), "next": "awaiting_approval", "reason": reason, "saga": saga}

    def _start_saga_by_hand(self, cmd: ActionCommand, incident: Incident, stored: StoredPlan, action: Action,
                            result: GateResult) -> dict:
        """A human picked the Git path from the plan (for example after a G-style refusal and resume)."""
        if result.refused_by is not None:
            self.command.record(incident.id, E.ACTION_REFUSED, cmd.actor, cmd.role, {
                "action_id": action.id, "plan_id": stored.plan.id, "kind": action.kind, "target": action.target,
                "idempotency_key": cmd.idempotency_key, "guard": result.refused_by.guard, "error": result.error_code,
                "message": result.message, "gate": result.as_dict()["decisions"], "status": incident.status.value,
            })
            raise gate_error(result)
        if incident.status not in (Status.PLANNING, Status.AWAITING_APPROVAL):
            raise InvalidTransition(f"Cannot open a revert PR while {incident.id} is {incident.status.value}",
                                    detail="a PR is opened from PLANNING or AWAITING_APPROVAL; resume first")
        if not self.repo.claim_key(cmd.idempotency_key, action.id, incident.id, self.clock.now()):
            replay = self._replay(cmd, wait=True)
            if replay is not None:
                return replay
            raise ValidationFailed("Idempotency key is in use", detail="another request with this key is running")
        out = self._open_saga(incident.id, stored, action, cmd.actor, cmd.role)
        doc = {"action_id": action.id, "outcome": "pr_opened" if out["next"] == "awaiting_approval" else "failed",
               "kind": action.kind, "target": action.target, "message": out.get("reason", ""),
               "idempotency_key": cmd.idempotency_key, "plan_id": stored.plan.id, "at": self.clock.now()}
        self.repo.finish_key(cmd.idempotency_key, to_jsonable(doc), self._last_event_id(incident.id))
        return {"outcome": doc["outcome"], "result": to_jsonable(doc), "saga": out.get("saga"), "next": out["next"]}

    def _finish_saga(self, cmd: ActionCommand, incident: Incident, stored: StoredPlan, action: Action) -> dict:
        """Approved: merge -> controller sync confirmed -> VERIFYING (verify runs as for any step).
        A deny sync window after the merge is not a failure: the saga waits (`waiting_sync`), the incident
        stays EXECUTING, and the worker retries the sync once the window has closed (`retry_waiting_syncs`)."""
        saga = self.repo.saga_for_action(action.id)
        row = self.repo.approval(action.id)
        runner = self._saga_runner(incident.id, cmd.actor, cmd.role)
        if incident.status is not Status.EXECUTING:
            self.command.transition(incident.id, Status.EXECUTING, "revert PR approved: merging", cmd.actor, cmd.role)
        saga["merge_key"], saga["merge_actor"], saga["merge_role"] = cmd.idempotency_key, cmd.actor, cmd.role
        runner.merge_and_sync(saga, action, stored.snapshot, row.approver if row else cmd.actor,
                              row.rationale if row else "")
        self.repo.save_saga(saga, self.clock.now())
        return self._after_sync(saga, incident.id, stored, action, cmd.idempotency_key, cmd.actor, cmd.role)

    def _after_sync(self, saga: dict, incident_id: str, stored: StoredPlan, action: Action, key: str,
                    actor: str, role: str) -> dict:
        sync = next(st for st in saga["steps"] if st["name"] == "sync")
        outcome = {"verifying": "applied", "waiting_sync": "waiting_sync"}.get(saga["status"], "failed")
        doc = {"action_id": action.id, "outcome": outcome,
               "before": {"object_ref": action.target, "fields": {f["field"]: f["from_value"] for f in action.args["fields"]}},
               "after": {"object_ref": action.target, "fields": sync["detail"].get("live") or {}},
               "message": sync["detail"].get("how") or saga.get("reason") or sync["detail"].get("reason", ""),
               "idempotency_key": key, "plan_id": stored.plan.id, "kind": action.kind,
               "target": action.target, "args": action.args, "actor": actor, "role": role,
               "at": self.clock.now(), "saga_id": saga["id"], "merge_sha": (saga.get("pr") or {}).get("merge_sha")}
        if outcome == "waiting_sync":
            self.repo.finish_key(key, to_jsonable(doc), self._last_event_id(incident_id))
            return {"outcome": "waiting_sync", "result": to_jsonable(doc), "saga": saga}
        if outcome == "failed":
            self.command.record(incident_id, E.ACTION_FAILED, actor, role, doc)
            self.repo.finish_key(key, to_jsonable(doc), self._last_event_id(incident_id))
            why = saga.get("reason") or sync["detail"].get("reason") or saga["status"]
            self._escalate(incident_id, f"revert PR did not reach the cluster: {why}", actor, role, stored=stored)
            return {"outcome": "failed", "result": to_jsonable(doc), "saga": saga}
        self.command.record(incident_id, E.ACTION_EXECUTED, actor, role, doc)
        first_event = self._last_event_id(incident_id)
        self.repo.finish_key(key, to_jsonable(doc), first_event)
        if self.command.get(incident_id).status is Status.EXECUTING:
            self.command.transition(incident_id, Status.VERIFYING, "revert merged and synced; verifying recovery",
                                    actor, role,
                                    outbox=[{"id": f"verify-{key}", "topic": "verify",
                                             "payload": {"incident_id": incident_id, "plan_id": stored.plan.id}}])
        return {"outcome": "applied", "result": to_jsonable(doc), "event_id": first_event, "saga": saga}

    def retry_waiting_syncs(self, now: datetime | None = None) -> list[str]:
        """Worker tick: a merged revert PR that a deny sync window held is synced once the window has closed.
        The run's clock is sim_now plus the wall time since the merge (as for controller reverts)."""
        now = now or self.clock.now()
        moved = []
        for saga in self.repo.sagas_waiting():
            stored = self.repo.get_plan(saga["plan_id"])
            action = next((a for a in stored.plan.actions if a.id == saga["action_id"]), None) if stored else None
            if action is None or not saga.get("merge_key"):
                continue
            merged_at = datetime.fromisoformat(next(st for st in saga["steps"] if st["name"] == "merge")["at"])
            run = stored.snapshot.run
            clock = run.sim_now + max(timedelta(0), now - merged_at)
            snapshot = dataclasses.replace(stored.snapshot, run=dataclasses.replace(run, sim_now=clock))
            actor, role = saga.get("merge_actor") or "auto-agent", saga.get("merge_role") or AGENT_ROLE
            self._saga_runner(saga["incident_id"], actor, role).sync(saga, action, snapshot)
            if saga["status"] == "waiting_sync":
                continue
            self.repo.save_saga(saga, self.clock.now())
            self._after_sync(saga, saga["incident_id"], stored, action, saga["merge_key"], actor, role)
            moved.append(saga["id"])
        return moved

    def _compensate_saga(self, incident_id: str, action: Action, reason: str, actor: str, role: str,
                         stored: StoredPlan) -> None:
        if action.kind != "open_revert_pr":
            return
        saga = self.repo.saga_for_action(action.id)
        if saga is None or saga["status"] in ("compensated", "done"):
            return
        self._saga_runner(incident_id, actor, role).compensate(saga, reason, stored.snapshot, pr_spec(action))
        self.repo.save_saga(saga, self.clock.now())

    def saga_verified(self, action_id: str, recovered: bool, note: str, actor: str, role: str) -> None:
        saga = self.repo.saga_for_action(action_id)
        if saga is None or saga["status"] != "verifying":
            return
        self._saga_runner(saga["incident_id"], actor, role).finish(saga, recovered, note)
        self.repo.save_saga(saga, self.clock.now())

    # ------------------------------------------------------------------ escalate / resume

    def evidence_bundle(self, incident_id: str, stored: StoredPlan | None = None) -> dict:
        incident = self.command.get(incident_id)
        history = self.store.history(incident_id) if hasattr(self.store, "history") else []
        verifications = [e.payload for e in history if e.type in (E.RECOVERY_VERIFIED, E.VERIFICATION_FAILED)]
        return {
            "attribution": to_jsonable(incident.attribution), "impact": to_jsonable(incident.impact),
            "plan": plan_doc(stored) if stored else None,
            "plans": [s.plan.id for s in self.repo.plans_for(incident_id)],
            "actions": [{"key": k.key, "action_id": k.action_id, "state": k.state, "result": k.result,
                         "in_effect": in_effect(k)}
                        for k in self.repo.keys_for(incident_id)],
            "verifications": verifications,
            "sagas": [{k: v for k, v in sg.items() if k != "steps"} | {"steps": [(st["name"], st["status"])
                       for st in sg["steps"]]} for sg in self.repo.sagas_for(incident_id)]
            if hasattr(self.repo, "sagas_for") else [],
            "trajectory": f"/api/incidents/{incident_id}/trajectory",
            "history": f"/api/history/{incident_id}",
        }

    def _escalate(self, incident_id: str, reason: str, actor: str, role: str, *, stored: StoredPlan | None = None,
                  guard: Any = None, first: tuple[str, dict] | None = None, extra: dict | None = None) -> None:
        incident = self.command.get(incident_id)
        if incident.status is Status.ESCALATED:
            return
        bundle = self.evidence_bundle(incident_id, stored)
        payload = {"reason": reason, "evidence_bundle": bundle, **(extra or {})}
        if guard is not None:
            payload["guard"] = {"guard": guard.guard, "reason": guard.reason, "detail": guard.detail}
        extra = ([first] if first else []) + [(E.INCIDENT_ESCALATED, payload)]
        if incident.status in ESCALATABLE_FROM:
            self.command.transition(incident_id, Status.ESCALATED, reason, actor, role, extra_events=extra)
        else:
            for type_, p in extra:
                self.command.record(incident_id, type_, actor, role, p)

    def resume(self, incident_id: str, reason: str, actor: str, role: str) -> dict:
        _require_reason(reason)
        if role not in HUMAN_ROLES:
            raise ForbiddenRole(f"Role {role!r} may not resume an incident", detail="resume is a human decision")
        incident = self.command.get(incident_id)
        history = self.store.history(incident_id) if hasattr(self.store, "history") else []
        last = next((e.payload.get("reason") for e in reversed(history) if e.type == E.INCIDENT_ESCALATED), None)
        self.command.transition(incident_id, Status.PLANNING, reason, actor, role,
                                payload={"escalation_reason": last, "resumed_from": incident.status.value})
        return to_jsonable(self.command.get(incident_id))

    # ------------------------------------------------------------------ helpers

    def _find_action(self, incident_id: str, action_id: str) -> tuple[StoredPlan, Action]:
        for stored in reversed(self.repo.plans_for(incident_id)):
            for a in stored.plan.actions:
                if a.id == action_id:
                    return stored, a
        raise NotFound(f"Action {action_id} not found for {incident_id}",
                       detail=f"no plan of {incident_id} has action {action_id!r}")

    def _executed_attempts(self, incident_id: str) -> list[dict]:
        """Reverts already applied in this incident, with what the last failed verification said about them:
        "cause removed, symptom persists" makes the next plan shed load instead of reverting again."""
        failed = None
        if hasattr(self.store, "history"):
            failed = next((e.payload.get("verification") or {} for e in reversed(self.store.history(incident_id))
                           if e.type == E.VERIFICATION_FAILED), None)
        storm = bool(failed) and failed.get("cause_removed") is True and failed.get("symptom_resolved") is False
        out = []
        for k in self.repo.keys_for(incident_id):
            r = k.result or {}
            if k.state == "done" and r.get("outcome") == "applied" and r.get("kind") in ROLLBACK_KINDS \
                    and not r.get("undone"):
                out.append({"action": "roll_back", "target": r.get("target"),
                            "applied_value": (r.get("args") or {}).get("to_value"), "at": r.get("at"),
                            "note": (f"applied earlier in this incident: {failed.get('note')}" if storm
                                     else "applied earlier in this incident and did not verify"),
                            **({"cause_removed": True, "symptom_resolved": False} if storm else {})})
        return out

    def _last_event_id(self, incident_id: str) -> str | None:
        if not hasattr(self.store, "history"):
            return None
        events = self.store.history(incident_id)
        return events[-1].id if events else None


def same_commit_fields(snapshot: SafetySnapshot, attribution: Any) -> list[dict]:
    """Other fields the causing commit changed on the same object (the corrected A/F/G readings change two)."""
    cause = getattr(attribution, "cause", None)
    if cause is None:
        return []
    origin = origin_change(snapshot, cause)
    if origin is None or not origin.sha:
        return []
    return [{"field": c.field, "previous": c.previous, "current": c.current, "change_event_id": c.id}
            for c in snapshot.changes
            if c.sha == origin.sha and c.source == origin.source and c.field
            and (c.object_kind, c.object_name) == (origin.object_kind, origin.object_name)]


ROLLBACK_KINDS = frozenset({"roll_back", "open_revert_pr"})


def _plan_id_of(payload: dict | None) -> str | None:
    p = payload or {}
    return p.get("id") or (p.get("plan") or {}).get("id")


def _merged(saga: dict) -> bool:
    return any(st["name"] == "merge" and st["status"] == "done" for st in saga.get("steps") or [])


def _primary(plan: Plan, mode: str = "simulated") -> Action | None:
    """The step that removes the cause, else the lowest rung. With remediation: git_pr the revert goes
    through Git (open_revert_pr); with simulated it is applied to the cluster (roll_back), which the
    safety chain refuses when a self-healing controller owns the object (scenario G)."""
    # A metastable storm (cause removed, symptom persists) is answered by shedding load, never the revert again.
    preferred = ("load_shed", "open_revert_pr", "roll_back") if mode == "git_pr" else ("load_shed", "roll_back")
    for kind in preferred:
        found = next((a for a in plan.actions if a.kind == kind), None)
        if found is not None:
            return found
    return plan.actions[0] if plan.actions else None


def origin_change(snapshot: SafetySnapshot, cause: Any) -> Any:
    """The ChangeEvent behind the attributed cause: by id, else the latest Git change to the same field
    with the same value (attribution and the safety feed may number change events differently)."""
    if cause is None:
        return None
    found = next((c for c in snapshot.changes if c.id == getattr(cause, "change_event_id", None)), None)
    if found is not None:
        return found
    ref = str(getattr(cause, "object_ref", "") or "")
    same = [c for c in snapshot.changes if c.source == "git" and c.field == getattr(cause, "field", None)
            and f"{c.object_kind}/{c.object_name}" == ref and str(c.current) == str(getattr(cause, "current", None))
            and c.at <= snapshot.run.sim_now]
    return max(same, key=lambda c: c.at) if same else None


def git_change(snapshot: SafetySnapshot, attribution: Any) -> dict | None:
    """Where the cause lives in Git, and the later commits on the same file a revert must not undo."""
    origin = origin_change(snapshot, getattr(attribution, "cause", None))
    if origin is None or origin.source != "git" or not origin.path:
        return None
    later = [{"sha": c.sha or c.id, "field": c.field, "message": c.message, "change_record": c.change_record,
              "is_emergency": c.is_emergency, "at": c.at.isoformat(), "author": c.author}
             for c in snapshot.changes
             if c.source == "git" and c.path == origin.path and c.at > origin.at and c.sha != origin.sha
             and c.field and c.at <= snapshot.run.sim_now]
    ctx = SafetyContext(sim_now=snapshot.run.sim_now, changes=snapshot.changes, controllers=snapshot.controllers,
                        sync_windows=snapshot.sync_windows)
    owners = owning_controllers(ctx, [origin])
    return {"repo": origin.repo, "path": origin.path, "sha": origin.sha, "later": later,
            "controller": owners[0].get("name") if owners else None}


def _require_reason(reason: str | None) -> None:
    if not reason or not reason.strip():
        raise ValidationFailed("A reason is required", detail="every decision is recorded with why")


def _policy_error(exc: PolicyError) -> DomainError:
    cls = {"FORBIDDEN_ROLE": ForbiddenRole}.get(exc.code, ValidationFailed)
    return cls(exc.message, detail="only platform or sre can raise autonomy or turn the kill switch off")
