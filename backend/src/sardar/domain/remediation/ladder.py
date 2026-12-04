"""Recovery ladder (R4): attribution + impact -> a plan, least to most invasive.

retry_with_backoff -> refresh -> circuit_break (single route) -> fall_back
-> roll_back (field-level) -> quarantine -> escalate

Which rungs apply depends on the failure mode (config/safety.yaml `ladder.by_failure_mode`).

Metastable state (R12): when a revert of the attributed change already ran (in the run's own history or
earlier in this incident) and verification or the counters say "cause removed, symptom persists", the
same revert is not offered again. A `load_shed` step comes in instead: it rejects the callers' retries and
excess calls to the overloaded upstream so its queue can drain. It rejects traffic on purpose, so its
blast radius is the upstream and all its callers (multi_service), which always holds it for a human.

Remediation-caused state (scenario H): when the attributed cause is itself a remediation that already ran
(attribution marks it `source: remediation`, or a roll_back in the run's history or this incident set the
very value the cause is now at), both revisions are broken: undoing that remediation restores the value it
was reverting, and repeating it changes nothing. No automatic step is offered, roll_back least of all: the
plan is a single escalate with the evidence bundle, and a human chooses the next value.
A rung that does not apply is listed in `skipped` with the reason, so the plan explains
itself. Restart and scale are never rungs; `excluded` says why for this failure mode.

Inputs are read duck-typed: Omi's `Attribution` / `Candidate` and Milon's
`ImpactAssessment` objects, or dicts with the same keys. Nothing here knows a record ID
or a scenario letter.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sardar.domain.remediation.model import Action, Autonomy, IdempotencyClass, LadderLevel, Plan
from sardar.domain.safety.config import SafetyConfig

RUNG_LEVEL = {
    "retry_with_backoff": LadderLevel.RETRY_WITH_BACKOFF,
    "refresh": LadderLevel.REFRESH,
    "circuit_break": LadderLevel.CIRCUIT_BREAK,
    "fall_back": LadderLevel.FALL_BACK,
    "roll_back": LadderLevel.ROLL_BACK,
    "quarantine": LadderLevel.QUARANTINE,
}

POOL_OVERFLOW = "pool_overflow"
_NEVER = {
    POOL_OVERFLOW: (
        "restart and scale are not on this ladder: restarting payments-side pods drops in-flight requests and "
        "reopens the same capped pool, and scaling adds more clients to it, so overflow (503 UO) gets worse"
    ),
}
_NEVER_DEFAULT = "restart and scale are not on this ladder: they drop in-flight requests and hide the cause"


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


@dataclass(frozen=True)
class SkippedRung:
    level: LadderLevel
    kind: str
    reason: str


@dataclass
class LadderPlan:
    plan: Plan
    skipped: list[SkippedRung] = field(default_factory=list)
    excluded: list[dict] = field(default_factory=list)
    basis: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "skipped": [{"level": int(s.level), "kind": s.kind, "reason": s.reason} for s in self.skipped],
            "excluded": self.excluded, "basis": self.basis,
        }


class LadderBuilder:
    def __init__(self, config: SafetyConfig, required_for: Callable[[str, dict], Autonomy] | None = None) -> None:
        self.config = config
        self.required_for = required_for or self._required_from_config

    def _required_from_config(self, kind: str, args: dict) -> Autonomy:
        keys = ([f"{kind}_{args['scope']}"] if args.get("scope") else []) + [kind]
        return next((self.config.per_action[k] for k in keys if k in self.config.per_action), Autonomy.L3)

    # --- entry point -----------------------------------------------------------------

    def build(self, attribution: Any, impact: Any, *, plan_id: str, incident_id: str, created_at: datetime,
              created_by: str = "rules", previous_attempts: list[dict] | tuple = (),
              next_action_id: Callable[[], str] | None = None, service: str | None = None,
              companion_fields: list[dict] | tuple = (), git: dict | None = None) -> LadderPlan:
        counter = iter(range(1, 100))
        new_id = next_action_id or (lambda: f"{plan_id}-A{next(counter)}")
        verdict = _get(attribution, "verdict")
        cause = _get(attribution, "cause")
        mode = _get(attribution, "failure_mode")
        service = service or _get(impact, "service") or _service_of(cause)
        basis = {"verdict": verdict, "failure_mode": mode, "intent": _get(attribution, "intent"),
                 "cause": _get(cause, "object_ref"), "service": service, "scope": _get(impact, "scope")}
        result = LadderPlan(Plan(plan_id, incident_id, [], created_by, None, created_at), basis=basis)
        result.excluded.append({"kinds": ["restart", "scale"], "reason": _NEVER.get(mode, _NEVER_DEFAULT)})

        if verdict != "attributed" or cause is None:
            why = {"declined": "cause declined: no automatic change without an attributed cause",
                   "needs_choice": "several candidates fit: an operator has to choose one"}.get(
                str(verdict), "no attributed cause")
            if verdict == "needs_choice":
                result.plan.actions.append(self._ask_operator(new_id(), plan_id, attribution, why))
            result.plan.actions.append(self._escalate(new_id(), plan_id, why, attribution))
            for kind, level in RUNG_LEVEL.items():
                result.skipped.append(SkippedRung(level, kind, why))
            return result

        caused_by = _remediation_caused(cause, previous_attempts)
        if caused_by is not None:
            ref, fld = _get(cause, "object_ref"), _get(cause, "field")
            what = _get(caused_by, "note") or "applied earlier"
            note = (f"the cause is a remediation that already ran: {_get(caused_by, 'action') or 'a remediation'} on "
                    f"{ref} set {fld} to {_get(cause, 'current')} ({what})")
            basis["state"] = "remediation_caused"
            basis["state_note"] = (f"{note}. Rolling it back restores {_get(cause, 'previous')}, the value it was "
                                   f"reverting, so both revisions are broken; repeating it changes nothing. "
                                   f"No automatic step: a human chooses the next value.")
            for kind, level in RUNG_LEVEL.items():
                result.skipped.append(SkippedRung(level, kind, (
                    f"{note}; rolling it back restores {_get(cause, 'previous')}, the value it was reverting, "
                    f"so the same pair of broken revisions would alternate" if kind == "roll_back" else
                    f"{note}; no automatic change until a human chooses the value")))
            result.plan.actions.append(self._escalate(
                new_id(), plan_id, f"{note}; both revisions are broken, a human chooses the next value", attribution))
            return result

        self._companions = [c for c in companion_fields if c.get("field") != _get(cause, "field")]
        storm = _metastable(cause, previous_attempts)
        if storm is not None:
            basis["state"] = "cause_removed_symptom_persists"
            basis["state_note"] = _get(storm, "note")
        rungs = self.config.rungs_by_failure_mode.get(str(mode), self.config.default_rungs)
        for kind, level in RUNG_LEVEL.items():
            if kind not in rungs:
                result.skipped.append(SkippedRung(level, kind, f"does not address failure mode {mode or 'unknown'}"))
                continue
            built = getattr(self, f"_{kind}")(new_id, plan_id, cause, impact, service, previous_attempts)
            if isinstance(built, str):
                result.skipped.append(SkippedRung(level, kind, built))
            else:
                result.plan.actions.append(built)
                if kind == "roll_back" and git:
                    result.plan.actions.append(self._open_revert_pr(new_id(), plan_id, built, git))

        if storm is not None:
            shed = self._load_shed(new_id(), plan_id, cause, impact, service, storm)
            at = next((i for i, a in enumerate(result.plan.actions) if a.ladder_level > LadderLevel.CIRCUIT_BREAK),
                      len(result.plan.actions))
            result.plan.actions.insert(at, shed)

        reason = ("every rung above was skipped" if not result.plan.actions
                  else "if the steps above do not verify, a human takes over with the evidence bundle")
        result.plan.actions.append(self._escalate(new_id(), plan_id, reason, attribution))
        return result

    # --- rungs -------------------------------------------------------------------------

    def _action(self, action_id: str, plan_id: str, kind: str, level: LadderLevel, target: str, args: dict, *,
                idempotency: IdempotencyClass, reversible: bool, note: str, blast: str, undo: dict | None) -> Action:
        return Action(
            id=action_id, plan_id=plan_id, ladder_level=level, kind=kind, target=target, args=args,
            idempotency_class=idempotency, reversible=reversible, reversibility_note=note, blast_radius=blast,
            required_autonomy=self.required_for(kind, args), requires_approval=False,
            approval_state="not_required", gate=[], undo=undo,
        )

    def _retry_with_backoff(self, new_id, plan_id, cause, impact, service, attempts) -> Action | str:
        route = _worst_route(impact)
        if not route:
            return "no affected route known to tune retries on"
        args = {"service": service, "route": route, "attempts": 2, "backoff": "exponential", "base_ms": 100}
        return self._action(new_id(), plan_id, "retry_with_backoff", LadderLevel.RETRY_WITH_BACKOFF, f"route:{route}", args,
                            idempotency=IdempotencyClass.IDEMPOTENT, reversible=True, blast="single_route",
                            note="sets the route's retry policy; undo restores the previous policy",
                            undo={"kind": "retry_with_backoff", "route": route, "restore": "previous"})

    def _refresh(self, new_id, plan_id, cause, impact, service, attempts) -> Action | str:
        if not service:
            return "no service known to refresh"
        args = {"service": service, "what": "endpoints"}
        return self._action(new_id(), plan_id, "refresh", LadderLevel.REFRESH, f"service:{service}", args,
                            idempotency=IdempotencyClass.IDEMPOTENT, reversible=True, blast="single_service",
                            note="re-reads endpoints and config from the control plane; nothing to undo", undo=None)

    def _circuit_break(self, new_id, plan_id, cause, impact, service, attempts) -> Action | str:
        route = _worst_route(impact)
        if not route:
            return "no affected route known; a service-wide breaker is too wide for this rung"
        args = {"service": service, "route": route, "scope": "single_route"}
        return self._action(new_id(), plan_id, "circuit_break", LadderLevel.CIRCUIT_BREAK, f"route:{route}", args,
                            idempotency=IdempotencyClass.IDEMPOTENT, reversible=True, blast="single_route",
                            note=f"fails {route} fast instead of queueing behind the pool; undo removes the breaker",
                            undo={"kind": "remove_circuit_break", "route": route})

    def _fall_back(self, new_id, plan_id, cause, impact, service, attempts) -> Action | str:
        to = self.config.fallbacks.get(service or "")
        if not to:
            return f"no fallback configured for {service or 'this service'}"
        args = {"service": service, "fallback": to}
        return self._action(new_id(), plan_id, "fall_back", LadderLevel.FALL_BACK, f"service:{service}", args,
                            idempotency=IdempotencyClass.IDEMPOTENT, reversible=True, blast="single_service",
                            note=f"routes {service} reads to {to}; undo routes them back",
                            undo={"kind": "fall_back", "service": service, "fallback": None})

    def _roll_back(self, new_id, plan_id, cause, impact, service, attempts) -> Action | str:
        ref, fld = _get(cause, "object_ref"), _get(cause, "field")
        previous, current = _get(cause, "previous"), _get(cause, "current")
        if not ref or not fld:
            return "the attributed cause is not a config field"
        if previous is None:
            return f"no previous value recorded for {fld}; nothing to roll back to"
        fields = [{"field": fld, "from_value": current, "to_value": previous}]
        fields += [{"field": c["field"], "from_value": c.get("current"), "to_value": c.get("previous")}
                   for c in getattr(self, "_companions", []) if c.get("previous") is not None]
        for f in fields:
            unsafe = self._unsafe(f["field"], f["to_value"])
            if unsafe:
                return unsafe
        for attempt in attempts:
            if _get(attempt, "action") == "roll_back" and _get(attempt, "target") == ref \
                    and str(_get(attempt, "applied_value")) == str(previous):
                # the note carries its own time as the fixture wrote it; the bare `at` is UTC
                note = _get(attempt, "note")
                tried = f": {note}" if note else f" at {_get(attempt, 'at')}"
                return f"rolling {fld} back to {previous} was already tried{tried}; the same step is not repeated"
        args = {"object_ref": ref, "field": fld, "from_value": current, "to_value": previous,
                "change_event_id": _get(cause, "change_event_id"), "via": "apply", "fields": fields}
        names = ", ".join(f"{f['field']} {f['from_value']} -> {f['to_value']}" for f in fields)
        return self._action(
            new_id(), plan_id, "roll_back", LadderLevel.ROLL_BACK, ref, args,
            idempotency=IdempotencyClass.IDEMPOTENT, reversible=True, blast="single_service",
            note=(f"field-level revert of the causing commit only ({names}); undo restores those values; "
                  f"changes from other commits stay as they are"),
            undo={"kind": "roll_back", "object_ref": ref, "field": fld, "to_value": current,
                  "fields": [{"field": f["field"], "from_value": f["to_value"], "to_value": f["from_value"]}
                             for f in fields]},
        )

    def _open_revert_pr(self, action_id: str, plan_id: str, roll_back: Action, git: dict) -> Action:
        """The same field-level revert, through Git: a PR the controller syncs after a human merges it (R11)."""
        a = roll_back.args
        sha = str(git.get("sha") or "")[:7]
        fields = a["fields"]
        names = ", ".join(f["field"].rsplit(".", 1)[-1] for f in fields)
        protect = list(git.get("later") or [])
        kept = "; ".join(f"{p['sha'][:7]} {p['field']}"
                         f"{' (' + p['change_record'] + ')' if p.get('change_record') else ''}" for p in protect)
        body = (f"Field-level revert of {sha} on {git['path']}: "
                + ", ".join(f"{f['field']} {f['from_value']} -> {f['to_value']}" for f in fields) + ". "
                + (f"Not `git revert {sha}` and not a checkout of the previous file revision: later commits on "
                   f"this file stay as they are ({kept})." if protect else "No later commit touches this file."))
        args = {"object_ref": a["object_ref"], "repo": git.get("repo") or "infra/mesh", "path": git["path"],
                "revert_of": git.get("sha"), "change_event_id": a.get("change_event_id"), "fields": fields,
                "field": a["field"], "from_value": a["from_value"], "to_value": a["to_value"],
                "branch": f"sardar/revert-{sha or 'change'}-{action_id.lower()}",
                "title": f"Revert {names} on {a['object_ref']} ({sha})", "body": body, "protect": protect,
                "controller": git.get("controller"), "via": "git_pr"}
        return self._action(
            action_id, plan_id, "open_revert_pr", LadderLevel.ROLL_BACK, a["object_ref"], args,
            idempotency=IdempotencyClass.IDEMPOTENT, reversible=True, blast="single_service",
            note=("Git-first: a PR with the field-level patch; CI checks it, a human merges it and the controller "
                  "syncs it, so nothing fights the controller. Compensations close the PR, revert the merge and "
                  "resync"),
            undo={"kind": "revert_merge", "object_ref": a["object_ref"], "path": git["path"]},
        )

    def _load_shed(self, action_id: str, plan_id: str, cause: Any, impact: Any, service: str | None,
                   storm: Any) -> Action:
        upstream = _get(storm, "upstream") or _service_of(cause) or service
        ref, fld = _get(cause, "object_ref"), _get(cause, "field")
        args = {"service": upstream, "caller": service, "level": "on", "retry_attempts": 0,
                "excess": "rejected at the caller's sidecar with 503 and retry-after; counted as mesh_rejected",
                "duration_minutes": 15,
                "cause": {"object_ref": ref, "field": fld, "bad_value": _get(cause, "current"),
                          "restored_value": _get(cause, "previous"), "reverted_by": _get(storm, "by")},
                "evidence": _get(storm, "note")}
        return self._action(
            action_id, plan_id, "load_shed", LadderLevel.CIRCUIT_BREAK, f"service:{upstream}", args,
            idempotency=IdempotencyClass.IDEMPOTENT, reversible=True, blast="multi_service",
            note=(f"stops {service or 'the callers'} retrying into {upstream} and rejects calls above its capacity so "
                  f"the queue drains; the cause ({fld}) is already back to {_get(cause, 'previous')}, so reverting "
                  f"again changes nothing. Undo turns shedding off; it ends by itself after 15 min"),
            undo={"kind": "load_shed", "service": upstream, "level": "off"},
        )

    def _quarantine(self, new_id, plan_id, cause, impact, service, attempts) -> Action | str:
        scope = _get(impact, "scope")
        pods = list(_get(impact, "affected_pods") or ())
        if scope not in ("subset", "replica") or not pods:
            return f"impact scope is {scope or 'unknown'}: there is no single pod or subset to isolate"
        pod = pods[0]
        args = {"service": service, "pod": pod, "scope": scope}
        return self._action(new_id(), plan_id, "quarantine", LadderLevel.QUARANTINE, f"pod:{pod}", args,
                            idempotency=IdempotencyClass.IDEMPOTENT, reversible=True, blast="single_pod",
                            note="takes the pod out of load balancing by label; undo puts it back",
                            undo={"kind": "unquarantine", "pod": pod})

    def _escalate(self, action_id: str, plan_id: str, reason: str, attribution: Any) -> Action:
        args = {"reason": reason, "missing_evidence": list(_get(attribution, "missing_evidence") or [])}
        return self._action(action_id, plan_id, "escalate", LadderLevel.ESCALATE, "incident", args,
                            idempotency=IdempotencyClass.IDEMPOTENT, reversible=True, blast="none",
                            note="hands the incident to a human with the evidence bundle; resume returns it to planning",
                            undo=None)

    def _ask_operator(self, action_id: str, plan_id: str, attribution: Any, reason: str) -> Action:
        options = [_get(c, "object_ref") for c in (_get(attribution, "candidates") or [])]
        args = {"question": reason, "options": [o for o in options if o]}
        return self._action(action_id, plan_id, "ask_operator", LadderLevel.ESCALATE, "incident", args,
                            idempotency=IdempotencyClass.IDEMPOTENT, reversible=True, blast="none",
                            note="asks the operator to choose; changes nothing", undo=None)

    def _unsafe(self, fld: str, value: str) -> str | None:
        for suffix, bad in self.config.unsafe_values.items():
            if fld.endswith(suffix) and str(value) in bad:
                return (f"the previous revision is broken too: {fld}={value} disables the pool, "
                        f"so rolling back would not recover")
        return None


def _remediation_caused(cause: Any, attempts: list | tuple) -> Any:
    """The remediation that set the value the cause is now at, or None.

    Attribution says so with `source: remediation`. Without that mark, a roll_back in the attempts whose
    target is the cause's object and whose applied value is the cause's current value (and, when the
    attempt names a field, the same field) is the change that produced the cause. Matched on values, never
    on an ID, so a regenerated fixture is read the same way."""
    ref, fld, current = _get(cause, "object_ref"), _get(cause, "field"), _get(cause, "current")
    match = next((a for a in attempts
                  if _get(a, "action") == "roll_back" and _get(a, "target") == ref
                  and current is not None and str(_get(a, "applied_value")) == str(current)
                  and _get(a, "field") in (None, fld)), None)
    if match is not None:
        return match
    if _get(cause, "source") == "remediation":
        return {"action": "a remediation", "note": _get(cause, "reason") or None}
    return None


def _metastable(cause: Any, attempts: list | tuple) -> Any:
    """A revert of this cause that removed it but left the symptom (from the run or an earlier step)."""
    ref, previous = _get(cause, "object_ref"), _get(cause, "previous")
    for attempt in attempts:
        if _get(attempt, "action") == "roll_back" and _get(attempt, "target") == ref \
                and str(_get(attempt, "applied_value")) == str(previous) \
                and _get(attempt, "cause_removed") is True and _get(attempt, "symptom_resolved") is False:
            return attempt
    return None


def _worst_route(impact: Any) -> str | None:
    """Milon's RouteCount (route, total, bad), or the contract Impact's plain route strings (first wins)."""
    routes = list(_get(impact, "affected_routes") or ())
    if not routes:
        return None
    if all(isinstance(r, str) for r in routes):
        return routes[0]
    worst = max(routes, key=lambda r: (_get(r, "bad", 0) or 0, _get(r, "total", 0) or 0))
    return worst if isinstance(worst, str) else _get(worst, "route")


def _service_of(cause: Any) -> str | None:
    ref = _get(cause, "object_ref") or ""
    return ref.partition("/")[2] or None


def build_plan(attribution: Any, impact: Any, config: SafetyConfig, **kw: Any) -> LadderPlan:
    required_for = kw.pop("required_for", None)
    return LadderBuilder(config, required_for).build(attribution, impact, **kw)
