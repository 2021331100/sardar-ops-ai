"""Verify and closure (R6, R12). Owner: Ebratul.

Two separate checks, recorded separately:
  cause_removed     the field the plan rolled back holds the restored value in the cluster
  symptom_resolved  the user-visible error rate stays inside the SLO for `hold_windows` windows
                    of post-remediation telemetry (Milon's sim telemetry behind TelemetryProbe)

Recovered = both. Otherwise `verification_failed` and back to PLANNING with the reason, unless the
same plan already failed `max_identical_plans` times: then ESCALATED with the evidence bundle, never
an endless retry (scenario H). Closure needs a recorded recovery (VERIFICATION_MISSING otherwise,
with `closure_refused` written) and a human.
"""
from __future__ import annotations

from typing import Any

from sardar.domain.codec import to_jsonable
from sardar.domain.errors import ForbiddenRole, InvalidTransition, ValidationFailed, VerificationMissing
from sardar.domain.events import EventType as E
from sardar.domain.remediation.drift import DIRECT_KINDS
from sardar.domain.remediation.ports import TelemetryProbe
from sardar.domain.remediation.service import HUMAN_ROLES, RemediationService, plan_signature
from sardar.domain.types import Status, Verification


def _applied(service: RemediationService, incident_id: str) -> list[dict]:
    return [k.result for k in service.repo.keys_for(incident_id)
            if k.state == "done" and (k.result or {}).get("outcome") == "applied"
            and (k.result or {}).get("kind") not in ("escalate", "ask_operator")]


def out_of_band_write(applied: list[dict]) -> bool:
    """Whether a reconciler would fight what is live: only a direct roll_back of Git-owned config counts,
    and only if no merged revert PR (a Git sync) came after it. load_shed, circuit breakers, retries and the
    other mesh settings act on objects no GitOps controller owns, and a revert PR is applied by the
    controller itself."""
    last_git = max((i for i, r in enumerate(applied) if r.get("kind") == "open_revert_pr"), default=-1)
    return any(r.get("kind") in DIRECT_KINDS and (r.get("args") or {}).get("via", "apply") == "apply"
               for r in applied[last_git + 1:])


def cause_check(cluster: Any, applied: list[dict]) -> tuple[bool, str]:
    rollbacks = [r for r in applied if r.get("kind") in ("roll_back", "open_revert_pr")]
    # Load shedding answers a cause that an earlier revert already removed: check that field instead.
    removed_earlier = [(r.get("args") or {}).get("cause") or {} for r in applied if r.get("kind") == "load_shed"]
    removed_earlier = [c for c in removed_earlier if c.get("object_ref") and c.get("field")]
    if not rollbacks and not removed_earlier:
        return False, "no executed step restores the changed field; the cause is still in place"
    notes = []
    ok = True
    for c in removed_earlier:
        live = cluster.current(c["object_ref"], c["field"])
        good = str(live) == str(c.get("restored_value")) and str(live) != str(c.get("bad_value"))
        ok = ok and good
        by = f" by {c['reverted_by']}" if c.get("reverted_by") else ""
        notes.append(f"{c['object_ref']} {c['field']} is {live} "
                     f"({'removed earlier' + by if good else 'still at the bad value ' + str(c.get('bad_value'))})")
    for r in rollbacks:
        args = r.get("args") or {}
        fields = args.get("fields") or [{"field": args.get("field"), "from_value": args.get("from_value"),
                                         "to_value": args.get("to_value")}]
        for f in fields:
            live = cluster.current(args.get("object_ref"), f["field"])
            good = str(live) == str(f["to_value"]) and str(live) != str(f["from_value"])
            ok = ok and good
            notes.append(f"{args.get('object_ref')} {f['field']} is {live} "
                         f"({'restored' if good else 'not restored to ' + str(f['to_value'])})")
    return ok, "; ".join(notes)


class VerifyService:
    def __init__(self, remediation: RemediationService, probe: TelemetryProbe) -> None:
        self.r = remediation
        self.probe = probe

    @staticmethod
    def due(incident: Any) -> bool:
        """VERIFYING and not yet recovered: a redelivered verify job or a second caller is a no-op."""
        v = incident.verification
        return incident.status is Status.VERIFYING and not (v is not None and v.recovered)

    def verify(self, incident_id: str, actor: str = "auto-agent", role: str = "agent") -> dict:
        command, config = self.r.command, self.r.config
        incident = command.get(incident_id)
        if incident.status is not Status.VERIFYING:
            raise InvalidTransition(f"Cannot verify {incident_id} in {incident.status.value}",
                                    detail=f"current status is {incident.status.value}; verify runs in VERIFYING")
        applied = _applied(self.r, incident_id)
        if not applied:
            raise ValidationFailed(f"{incident_id} has no executed action to verify",
                                   detail="execute a plan step first")
        stored = self.r.get_plan(applied[-1]["plan_id"])
        snapshot = stored.snapshot
        cluster = self.r.clusters.for_run(snapshot)
        cause_removed, cause_note = cause_check(cluster, applied)

        budget_rate = 1.0 - self.probe.objective(incident.service)
        threshold = budget_rate * config.symptom_max_burn
        load_shed = any(r.get("kind") == "load_shed" for r in applied)
        out_of_band = out_of_band_write(applied)
        restored = [((r.get("args") or {}).get("object_ref"), f["field"], f["to_value"])
                    for r in applied if r.get("kind") in ("roll_back", "open_revert_pr")
                    for f in ((r.get("args") or {}).get("fields") or [])]
        restored += [(c.get("object_ref"), c.get("field"), c.get("restored_value"))
                     for r in applied if r.get("kind") == "load_shed"
                     for c in [(r.get("args") or {}).get("cause") or {}] if c.get("field")]
        windows = [self.probe.window(snapshot.run, cluster, i, snapshot.run.sim_now, out_of_band, load_shed,
                                     fields=restored)
                   for i in range(1, max(1, config.hold_windows) + 1)]
        seconds = sum(w["seconds"] for w in windows) or 1
        pooled = sum(w["error_rate_after"] * w["seconds"] for w in windows) / seconds
        burn = pooled / budget_rate if budget_rate > 0 else 0.0
        symptom_resolved = pooled <= threshold
        recovered = cause_removed and symptom_resolved
        if recovered:
            note = (f"recovered: {cause_note}; error rate {pooled:.3%} over {len(windows)} windows "
                    f"(burn {burn:.1f}x, limit {config.symptom_max_burn:g}x)")
        elif cause_removed:
            note = f"cause removed, symptom persists: error rate {pooled:.2%} (burn {burn:.1f}x); {windows[-1]['reason']}"
        else:
            note = f"not recovered: {cause_note}; {windows[-1]['reason']}"
        verification = Verification(
            incident_id=incident_id, cause_removed=cause_removed, symptom_resolved=symptom_resolved,
            hold_seconds=int(sum(w["seconds"] for w in windows)),
            sli_before=round(1.0 - windows[0]["error_rate_before"], 6),
            sli_after=round(1.0 - windows[-1]["error_rate_after"], 6),
            recovered=recovered, note=note, recorded_at=self.r.clock.now(),
        )
        signature = plan_signature(stored.plan)
        payload = {"verification": to_jsonable(verification), "plan_id": stored.plan.id,
                   "plan_signature": signature, "threshold": threshold, "error_rate": pooled, "burn": burn,
                   "windows": [{k: v for k, v in w.items() if k != "observations"} for w in windows]}
        if applied[-1].get("kind") == "open_revert_pr":
            self.r.saga_verified(applied[-1]["action_id"], recovered, note, actor, role)
        if recovered:
            command.record(incident_id, E.RECOVERY_VERIFIED, actor, role, payload)
            return {"verification": to_jsonable(verification), "next": "close", "windows": payload["windows"]}

        history = self.r.store.history(incident_id)
        same = 1 + sum(1 for e in history if e.type == E.VERIFICATION_FAILED
                       and e.payload.get("plan_signature") == signature)
        if same >= config.max_identical_plans:
            reason = (f"the same plan failed verification {same} times (limit {config.max_identical_plans}): "
                      f"{note}")
            self.r._escalate(incident_id, reason, actor, role, stored=stored,
                             first=(E.VERIFICATION_FAILED, payload))
            nxt = "escalated"
        else:
            command.transition(incident_id, Status.PLANNING, f"verification failed: {note}", actor, role,
                               extra_events=[(E.VERIFICATION_FAILED, payload)])
            nxt = "planning"
        return {"verification": to_jsonable(verification), "next": nxt, "windows": payload["windows"]}

    def close(self, incident_id: str, recovery_note: str, actor: str, role: str) -> dict:
        command = self.r.command
        if role not in HUMAN_ROLES:
            raise ForbiddenRole(f"Role {role!r} may not close an incident",
                                detail=f"closure is a human decision: {', '.join(sorted(HUMAN_ROLES))}")
        if not recovery_note or not recovery_note.strip():
            raise ValidationFailed("recovery_note is required", detail="say what recovered and how you know")
        incident = command.get(incident_id)
        if incident.verification is None or not incident.verification.recovered:
            reason = ("no recorded verification" if incident.verification is None
                      else f"the last verification did not recover: {incident.verification.note}")
            command.record(incident_id, E.CLOSURE_REFUSED, actor, role,
                           {"reason": reason, "status": incident.status.value, "recovery_note": recovery_note})
            raise VerificationMissing(f"Cannot close {incident_id}: {reason}",
                                      detail=f"incident stays in {incident.status.value}; run verification first")
        command.transition(
            incident_id, Status.RESOLVED, "closed after verified recovery", actor, role,
            payload={"closure": {"recovery_note": recovery_note, "closed_by": actor}},
            extra_events=[(E.INCIDENT_RESOLVED, {
                "budget_consumed": incident.budget_consumed, "recovery_note": recovery_note,
                "verification": to_jsonable(incident.verification),
            })],
        )
        return to_jsonable(command.get(incident_id))
