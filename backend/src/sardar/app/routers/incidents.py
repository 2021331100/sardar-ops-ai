"""Incidents API (CONTRACTS.md §9, statement §9, §12). Owner: Sagor.

GET /incidents, GET /incidents/{id}, PATCH /incidents/{id}, POST /incidents/{id}/reopen, GET /history/{entity_id}.
Reads come from the incidents_view projection; every write goes through IncidentCommandService.
Writes need X-Role / X-Actor headers and fail closed (DEGRADED_READ_ONLY) when the store is unhealthy.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Header, Query, Response
from pydantic import BaseModel, Field

from sardar.app.deps import incident_command, require_writable, store
from sardar.domain.codec import to_jsonable
from sardar.domain.errors import ForbiddenRole, NotFound, ValidationFailed
from sardar.domain.incidents import HUMAN_ROLES, event_category, incident_to_doc
from sardar.domain.types import Severity, Status

router = APIRouter(tags=["incidents"])

Role = Annotated[str, Header(alias="X-Role")]
Actor = Annotated[str, Header(alias="X-Actor")]


def _enum(cls, value: str | None, name: str):
    if value is None:
        return None
    try:
        return cls(value).value
    except ValueError:
        raise ValidationFailed(
            f"Unknown {name} {value!r}", detail=f"{name} must be one of {[m.value for m in cls]}"
        ) from None


def _require_human(role: str, action: str) -> None:
    if role not in HUMAN_ROLES:
        raise ForbiddenRole(
            f"Role {role!r} may not {action}",
            detail=f"requires a human role: {', '.join(sorted(HUMAN_ROLES))}",
        )


_require_writable = require_writable  # shared fail-closed guard (app/deps.py)


@router.get("/incidents", response_model=list[dict])
def list_incidents(
    severity: str | None = None, status: str | None = None, service: str | None = None
) -> Response:
    # the stored projection docs go out as they are (own latency SLO route, polled every 2 s)
    body = store().list_incidents_json(
        severity=_enum(Severity, severity, "severity"),
        status=_enum(Status, status, "status"),
        service=service,
    )
    return Response(content=body, media_type="application/json")


@router.get("/incidents/{incident_id}")
def get_incident(incident_id: str) -> dict:
    return incident_to_doc(incident_command().get(incident_id))


class IncidentPatch(BaseModel):
    reason: str = Field(min_length=1, description="Why; recorded in history")
    severity: Severity | None = None
    status: Literal["NEEDS_REVIEW"] | None = Field(
        default=None, description="Only NEEDS_REVIEW (ask a human to review) can be set here"
    )


@router.patch("/incidents/{incident_id}")
def patch_incident(incident_id: str, body: IncidentPatch, x_role: Role, x_actor: Actor) -> dict:
    _require_human(x_role, "change an incident")
    if body.severity is None and body.status is None:
        raise ValidationFailed("Nothing to change", detail="send severity and/or status with a reason")
    _require_writable()
    svc = incident_command()
    incident = svc.get(incident_id)
    if body.severity is not None and body.severity is not incident.severity:
        incident = svc.change_severity(incident_id, body.severity, body.reason, x_actor, x_role)
    if body.status is not None:
        incident = svc.transition(incident_id, Status.NEEDS_REVIEW, body.reason, x_actor, x_role)
    return incident_to_doc(incident)


class ReopenBody(BaseModel):
    reason: str = Field(min_length=1, description="Evidence that the recovery did not hold")


@router.post("/incidents/{incident_id}/reopen")
def reopen_incident(incident_id: str, body: ReopenBody, x_role: Role, x_actor: Actor) -> dict:
    _require_human(x_role, "reopen an incident")
    _require_writable()
    return incident_to_doc(incident_command().reopen(incident_id, body.reason, x_actor, x_role))


@router.get("/history/{entity_id}")
def history(
    entity_id: str,
    category: Annotated[Literal["decision", "processing", "agent"] | None, Query()] = None,
) -> list[dict]:
    events = store().history(entity_id)
    if not events:
        raise NotFound(f"No history for {entity_id}", detail=f"no incident, plan or action with id {entity_id!r}")
    out = []
    for e in events:
        cat = event_category(e)
        if category is None or cat == category:
            out.append({**to_jsonable(e), "category": cat})
    return out
