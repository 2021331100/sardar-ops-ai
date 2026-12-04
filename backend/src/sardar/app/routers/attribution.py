"""Attribution API (owner: Omi): read the attribution, and let a human confirm, correct or decline it.

GET  /incidents/{id}/attribution
POST /incidents/{id}/attribution {action: confirm | correct | decline, rationale, correction?}

The model and the rules only propose. These operator decisions are recorded as
``cause_confirmed`` / ``cause_corrected`` events through the IncidentCommand port,
with before, after and rationale, and they are the input the Learn step reads.
"""

from __future__ import annotations

import dataclasses
from typing import Annotated, Literal

from fastapi import APIRouter, Header
from pydantic import BaseModel, Field

from sardar.adapters.reasoning.learning_store import LearningStore
from sardar.app.config import settings
from sardar.app.deps import clock, incident_command, require_writable
from sardar.domain.codec import to_jsonable
from sardar.domain.errors import ForbiddenRole, NotFound, ValidationFailed
from sardar.domain.events import EventType
from sardar.domain.incidents import HUMAN_ROLES
from sardar.domain.learn.rules import LearnedRule
from sardar.domain.types import Attribution, Candidate, EvidenceKind, EvidenceRef, Status

router = APIRouter(tags=["attribution"])

Role = Annotated[str, Header(alias="X-Role")]
Actor = Annotated[str, Header(alias="X-Actor")]


class Correction(BaseModel):
    object_ref: str = Field(min_length=1, description="e.g. DestinationRule/ledger-service")
    field: str = Field(min_length=1)
    previous: str | None = None
    current: str | None = None
    change_event_id: str | None = None


class ReviewBody(BaseModel):
    action: Literal["confirm", "correct", "decline"]
    rationale: str = Field(min_length=1, description="Why; recorded in history and used by Learn")
    correction: Correction | None = None
    rule: dict | None = Field(
        default=None,
        description=(
            "Optional rule for later attributions: {kind: intent, author?, message_prefix?, intent} or "
            "{kind: exclude_object, object_ref, service?}"
        ),
    )


def _current(incident_id: str) -> tuple[object, Attribution]:
    incident = incident_command().get(incident_id)
    if incident.attribution is None:
        raise NotFound(
            f"Incident {incident_id} has no attribution yet", detail="the attribute stage has not run"
        )
    return incident, incident.attribution


@router.get("/incidents/{incident_id}/attribution")
def get_attribution(incident_id: str) -> dict:
    _, att = _current(incident_id)
    return to_jsonable(att)


def _corrected(att: Attribution, c: Correction, rationale: str) -> Attribution:
    known = next(
        (x for x in att.candidates if c.change_event_id and x.change_event_id == c.change_event_id), None
    )
    evidence = list(known.evidence) if known else []
    if c.change_event_id and not known:
        evidence.append(EvidenceRef(EvidenceKind.CHANGE, c.change_event_id, None, "named by the operator"))
    cause = Candidate(
        object_ref=c.object_ref,
        field=c.field,
        previous=c.previous,
        current=c.current,
        change_event_id=c.change_event_id,
        source=known.source if known else "operator",
        mechanism=known.mechanism if known else "named by the operator",
        rank=1,
        reason=f"operator correction: {rationale}",
        evidence=evidence,
    )
    others = [x for x in att.candidates if x is not known]
    return dataclasses.replace(
        att, verdict="attributed", cause=cause, candidates=[cause, *others], review_state="corrected"
    )


def _record_review(svc, incident, incident_id, event, x_actor, x_role, body, correction_id, att, after) -> None:
    svc.record(
        incident_id,
        event,
        x_actor,
        x_role,
        {
            "actor": x_actor,
            "action": body.action,
            "rationale": body.rationale,
            "correction_id": correction_id,
            "rule": body.rule,
            "before": to_jsonable(att),
            "after": to_jsonable(after),
        },
    )
    status = incident.status
    if after.cause is not None and status == Status.NEEDS_REVIEW:
        svc.transition(incident_id, Status.ATTRIBUTING, "operator named the cause", x_actor, x_role)
        status = Status.ATTRIBUTING
    if after.cause is not None and status == Status.ATTRIBUTING:
        svc.transition(incident_id, Status.ATTRIBUTED, body.rationale, x_actor, x_role)
    elif after.cause is None and status == Status.ATTRIBUTING:
        svc.transition(incident_id, Status.NEEDS_REVIEW, body.rationale, x_actor, x_role)


@router.post("/incidents/{incident_id}/attribution")
def review_attribution(incident_id: str, body: ReviewBody, x_role: Role, x_actor: Actor) -> dict:
    require_writable()  # fail closed before anything else (CONTRACTS.md reliability rules)
    if x_role not in HUMAN_ROLES:
        raise ForbiddenRole(
            f"Role {x_role!r} may not review an attribution",
            detail=f"requires a human role: {', '.join(sorted(HUMAN_ROLES))}",
        )
    incident, att = _current(incident_id)
    svc = incident_command()

    if body.action == "confirm":
        if att.cause is None:
            raise ValidationFailed(
                "Nothing to confirm", detail=f"verdict is {att.verdict}; use correct or decline"
            )
        after = dataclasses.replace(att, review_state="confirmed")
        event = EventType.CAUSE_CONFIRMED
    elif body.action == "correct":
        if body.correction is None:
            raise ValidationFailed(
                "A correction needs the cause", detail="send correction {object_ref, field, ...}"
            )
        after = _corrected(att, body.correction, body.rationale)
        event = EventType.CAUSE_CORRECTED
    else:
        if incident.status not in (Status.ATTRIBUTING, Status.NEEDS_REVIEW):
            raise ValidationFailed(
                f"Cannot decline while the incident is {incident.status.value}",
                detail="the lifecycle allows NEEDS_REVIEW only from ATTRIBUTING; correct the cause or reopen",
            )
        after = dataclasses.replace(
            att,
            verdict="declined",
            cause=None,
            review_state="corrected",
            unknowns=[*att.unknowns, f"declined by {x_actor}: {body.rationale}"],
        )
        event = EventType.CAUSE_CORRECTED

    if body.rule is not None:
        try:
            LearnedRule.from_dict("COR-check", body.rationale, body.rule)
        except ValueError as exc:
            raise ValidationFailed("Invalid learning rule", detail=str(exc)) from None
    learning = LearningStore(settings().db_path)
    correction_id = learning.add_correction(
        incident_id=incident_id,
        kind=body.action,
        actor=x_actor,
        role=x_role,
        before=to_jsonable(att),
        after=to_jsonable(after),
        rationale=body.rationale,
        rule=body.rule,
        at=clock().now(),
    )
    try:
        _record_review(svc, incident, incident_id, event, x_actor, x_role, body, correction_id, att, after)
    except BaseException:
        # the history did not take the review, so its rule must not change later attributions
        learning.delete_correction(correction_id)
        raise
    return to_jsonable(after)
