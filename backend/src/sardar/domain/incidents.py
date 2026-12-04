"""Incident command side + projection (statement §8, §9; CONTRACTS.md §4-6). Owner: Sagor. Standard library only.

- `project()` folds one event into the Incident read model. The store calls it inside the same transaction
  that appends the event, so incidents_view never disagrees with the event stream, and `rebuild()` replays
  the whole stream through the same function.
- `IncidentCommandService` is the only writer of incident state (driving port IncidentCommand). Status
  changes go through lifecycle.check_transition() and always write a `status_changed` event.

Event linking convention: events about an incident's plans/actions carry correlation_id = incident id, so
GET /history/{incident_id} returns them too.
"""

from __future__ import annotations

import dataclasses
from typing import Any

from sardar.domain.codec import from_dict, to_jsonable
from sardar.domain.errors import InvalidTransition, NotFound, ValidationFailed, VersionConflict
from sardar.domain.events import ALL_EVENT_TYPES, DomainEvent, EventType
from sardar.domain.ids import IdGenerator
from sardar.domain.lifecycle import check_transition
from sardar.domain.ports import AuditStore, Clock, IncidentViews
from sardar.domain.types import (
    Anomaly,
    Attribution,
    Autonomy,
    Impact,
    Incident,
    Severity,
    SliReport,
    Status,
    Verification,
)

E = EventType

HUMAN_ROLES = frozenset({"sre", "platform", "service_owner", "manager"})
ALL_ROLES = HUMAN_ROLES | {"agent"}
AGENT_EVENTS = frozenset({E.AGENT_STEP, E.GUARDRAIL_TRIGGERED, E.INJECTION_FLAGGED})

# Written only by this service (open / transition / reopen), never through record().
_RESERVED = frozenset({E.INCIDENT_DETECTED, E.STATUS_CHANGED, E.INCIDENT_REOPENED})


def event_category(event: DomainEvent) -> str:
    """History filter: agent (trajectory/guardrails) | decision (a human acted) | processing (the pipeline)."""
    if event.type in AGENT_EVENTS:
        return "agent"
    if event.role in HUMAN_ROLES:
        return "decision"
    return "processing"


# ---------------------------------------------------------------- projection

def _payload_obj(payload: dict, key: str) -> dict | None:
    """Payload may carry the object under `key` or be the object itself (CONTRACTS §5: "SliReport (dict)")."""
    inner = payload.get(key)
    if isinstance(inner, dict):
        return inner
    return payload


def project(incident: Incident | None, event: DomainEvent) -> Incident | None:
    """Apply one incident-entity event to the read model. Pure; returns a new Incident."""
    p = event.payload
    if event.type == E.INCIDENT_DETECTED:
        return Incident(
            id=event.entity_id,
            run_id=p["run_id"],
            service=p["service"],
            summary=p.get("summary", ""),
            signature=p["signature"],
            status=Status.DETECTED,
            severity=Severity(p.get("severity", Severity.UNATTRIBUTED.value)),
            severity_reason=p.get("severity_reason", ""),
            autonomy=Autonomy(p.get("autonomy", Autonomy.L1.value)),
            sli=None,
            impact=None,
            attribution=None,
            plan_ids=[],
            verification=None,
            budget_consumed=None,
            opened_at=event.ts,
            closed_at=None,
            recurrence_of=p.get("recurrence_of"),
            version=1,
        )
    if incident is None:
        return None  # event for an incident we never saw opened; history keeps it, the view ignores it

    changes: dict[str, Any] = {"version": incident.version + 1}
    t = event.type
    if t == E.STATUS_CHANGED:
        to = Status(p["to"])
        changes["status"] = to
        if to is Status.RESOLVED:
            changes["closed_at"] = event.ts
        elif incident.status is Status.RESOLVED:  # reopen: closure stays in history, view needs a new one
            changes["closed_at"] = None
            changes["verification"] = None
    elif t == E.INDICATOR_COMPUTED:
        sli = from_dict(SliReport, _payload_obj(p, "sli"))
        changes["sli"] = sli
        changes["budget_consumed"] = sli.budget_consumed
    elif t == E.SEVERITY_CHANGED:
        changes["severity"] = Severity(p["to"])
        changes["severity_reason"] = p.get("reason", "")
        if isinstance(p.get("impact"), dict):
            changes["impact"] = from_dict(Impact, p["impact"])
    elif t in (E.CAUSE_ATTRIBUTED, E.CAUSE_DECLINED):
        att = p.get("attribution", p if "verdict" in p else None)
        if isinstance(att, dict):
            changes["attribution"] = from_dict(Attribution, att)
    elif t in (E.CAUSE_CONFIRMED, E.CAUSE_CORRECTED):
        after = p.get("after")
        if isinstance(after, dict) and "verdict" in after:
            changes["attribution"] = from_dict(Attribution, after)
        elif incident.attribution is not None:
            state = "confirmed" if t == E.CAUSE_CONFIRMED else "corrected"
            changes["attribution"] = dataclasses.replace(incident.attribution, review_state=state)
    elif t == E.PLAN_PROPOSED:
        plan_id = p.get("id") or (p.get("plan") or {}).get("id")
        if plan_id and plan_id not in incident.plan_ids:
            changes["plan_ids"] = [*incident.plan_ids, plan_id]
    elif t == E.RECOVERY_VERIFIED:
        changes["verification"] = from_dict(Verification, _payload_obj(p, "verification"))
    elif t == E.INCIDENT_RESOLVED:
        if p.get("budget_consumed") is not None:
            changes["budget_consumed"] = float(p["budget_consumed"])
    elif t == E.AUTONOMY_CHANGED:
        changes["autonomy"] = Autonomy(p["to"])
    return dataclasses.replace(incident, **changes)


def incident_to_doc(incident: Incident) -> dict:
    return to_jsonable(incident)


def incident_from_doc(doc: dict) -> Incident:
    return from_dict(Incident, doc)


# ---------------------------------------------------------------- command service

class IncidentCommandService:
    """Implements the IncidentCommand port. API and worker change incident state only through this."""

    def __init__(
        self,
        store: AuditStore,
        views: IncidentViews,
        ids: IdGenerator,
        clock: Clock,
        default_autonomy: Autonomy = Autonomy.L1,
    ) -> None:
        self.store = store
        self.views = views
        self.ids = ids
        self.clock = clock
        self.default_autonomy = default_autonomy

    # -- helpers
    def _event(self, incident_id: str, type_: str, actor: str, role: str, payload: dict) -> DomainEvent:
        return DomainEvent(
            id=self.ids.next_id("event"),
            seq=None,
            entity_id=incident_id,
            entity_type="incident",
            type=type_,
            actor=actor,
            role=role,
            ts=self.clock.now(),
            payload=to_jsonable(payload),
            correlation_id=incident_id,
        )

    @staticmethod
    def _check_role(role: str) -> None:
        if role not in ALL_ROLES:
            raise ValidationFailed(f"Unknown role {role!r}", detail=f"role must be one of {sorted(ALL_ROLES)}")

    # -- IncidentCommand
    def get(self, incident_id: str) -> Incident:
        incident = self.views.get_incident(incident_id)
        if incident is None:
            raise NotFound(f"Incident {incident_id} not found", detail=f"no incident with id {incident_id!r}")
        return incident

    def open(self, anomaly: Anomaly, actor: str, role: str = "agent") -> Incident:
        """Open an incident for `anomaly`, or join the open one with the same signature (dedup).

        Same signature after the previous incident was RESOLVED -> a new incident with recurrence_of set.
        A concurrent open of the same signature loses on the store's unique index and retries as a join.

        Alert storm (scenario O): when `anomaly.detail["group_key"]` is set (the common upstream that the
        observer or correlator found, e.g. "upstream:fx-rates-cache"), an anomaly of the same run with the same
        group_key joins that run's open incident as a related observation instead of opening its own.
        """
        group_key = anomaly.detail.get("group_key") if isinstance(anomaly.detail, dict) else None
        for _ in range(3):
            matches = self.views.incidents_by_signature(anomaly.signature)
            live = next((i for i in matches if i.status is not Status.RESOLVED), None)
            related = False
            if live is None and group_key and hasattr(self.views, "incidents_by_group"):
                grouped = self.views.incidents_by_group(anomaly.run_id, str(group_key))
                live = next((i for i in grouped if i.status is not Status.RESOLVED), None)
                related = live is not None
            if live is not None:
                payload = {
                    "signature": anomaly.signature,
                    "service": anomaly.service,
                    "kind": anomaly.kind,
                    "run_id": anomaly.run_id,
                    "detected_at": anomaly.detected_at,
                    "detail": anomaly.detail,
                }
                if related:
                    payload |= {"related": True, "group_key": group_key}
                self.record(live.id, E.OBSERVATION_ADDED, actor, role, payload)
                return self.get(live.id)
            previous = matches[0].id if matches else None
            incident_id = self.ids.next_id("incident")
            payload = {
                "signature": anomaly.signature,
                "service": anomaly.service,
                "run_id": anomaly.run_id,
                "kind": anomaly.kind,
                "detected_at": anomaly.detected_at,
                "summary": f"{anomaly.kind} anomaly on {anomaly.service}",
                "severity": Severity.UNATTRIBUTED.value,
                "severity_reason": "awaiting impact assessment",
                "autonomy": self.default_autonomy.value,
                "recurrence_of": previous,
                "detail": anomaly.detail,
            }
            if group_key:
                payload["group_key"] = str(group_key)
            event = self._event(incident_id, E.INCIDENT_DETECTED, actor, role, payload)
            try:
                self.store.append([event], expected_version=0)
            except VersionConflict:
                continue  # someone opened the same signature first: loop and join it
            return self.get(incident_id)
        raise VersionConflict("Could not open incident", detail=f"signature {anomaly.signature!r} kept conflicting")

    def transition(
        self,
        incident_id: str,
        to: Status,
        reason: str,
        actor: str,
        role: str,
        payload: dict | None = None,
        *,
        extra_events: list[tuple[str, dict]] | None = None,
        outbox: list[dict] | None = None,
    ) -> Incident:
        """Move the incident to `to`. Raises InvalidTransition / VerificationMissing and writes nothing then.

        RESOLVED needs a recorded verification that recovered AND payload["closure"].
        `extra_events` (type, payload) are written atomically before the status_changed event.
        """
        self._check_role(role)
        if not reason or not reason.strip():
            raise ValidationFailed("reason is required", detail="every status change records a reason")
        incident = self.get(incident_id)
        payload = dict(payload or {})
        check_transition(
            incident.status,
            to,
            has_verification=incident.verification is not None and incident.verification.recovered,
            has_closure=bool(payload.get("closure")),
        )
        events = [self._event(incident_id, t, actor, role, p) for t, p in (extra_events or [])]
        events.append(
            self._event(
                incident_id,
                E.STATUS_CHANGED,
                actor,
                role,
                {**payload, "from": incident.status.value, "to": to.value, "reason": reason},
            )
        )
        self.store.append(events, outbox=outbox, expected_version=incident.version)
        return self.get(incident_id)

    def record(
        self,
        incident_id: str,
        event_type: str,
        actor: str,
        role: str,
        payload: dict,
        *,
        outbox: list[dict] | None = None,
    ) -> None:
        """Append a non-status event (indicator_computed, cause_attributed, plan_proposed, ...)."""
        self._check_role(role)
        if event_type not in ALL_EVENT_TYPES:
            raise ValidationFailed(f"Unknown event type {event_type!r}", detail="see CONTRACTS.md §5")
        if event_type in _RESERVED:
            raise ValidationFailed(
                f"{event_type} cannot be recorded directly",
                detail="use open(), transition() or reopen()",
            )
        incident = self.get(incident_id)
        event = self._event(incident_id, event_type, actor, role, payload)
        self.store.append([event], outbox=outbox, expected_version=incident.version)

    # -- operator commands used by the incidents router
    def change_severity(self, incident_id: str, to: Severity, reason: str, actor: str, role: str) -> Incident:
        if not reason or not reason.strip():
            raise ValidationFailed("reason is required", detail="a severity change must state why")
        incident = self.get(incident_id)
        self.record(
            incident_id,
            E.SEVERITY_CHANGED,
            actor,
            role,
            {"from": incident.severity.value, "to": to.value, "reason": reason},
        )
        return self.get(incident_id)

    def reopen(self, incident_id: str, reason: str, actor: str, role: str) -> Incident:
        """RESOLVED -> ATTRIBUTING. The earlier closure and verification stay in history."""
        incident = self.get(incident_id)
        if incident.status is not Status.RESOLVED:
            raise InvalidTransition(
                f"Cannot reopen {incident_id}: it is not resolved",
                detail=f"current status is {incident.status.value}; only RESOLVED incidents can be reopened",
            )
        previous_closure = {
            "closed_at": incident.closed_at,
            "verification": incident.verification,
            "budget_consumed": incident.budget_consumed,
        }
        return self.transition(
            incident_id,
            Status.ATTRIBUTING,
            reason,
            actor,
            role,
            extra_events=[(E.INCIDENT_REOPENED, {"reason": reason, "previous_closure": previous_closure})],
            outbox=[{"topic": "run_pipeline", "payload": {"incident_id": incident_id, "from_stage": "correlate"}}],
        )

