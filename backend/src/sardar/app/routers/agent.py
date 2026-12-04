"""Agent API (owner: Omi): the agent's trajectory and the human takeover.

GET  /incidents/{id}/trajectory       every agent step, with its guardrail decisions
POST /incidents/{id}/agent/takeover   a human takes over; the loop stops before its next step

The trajectory is read from the incident's history (``agent_step`` and
``guardrail_triggered`` events), so it is the same record the audit trail holds.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Header
from pydantic import BaseModel, Field

from sardar.adapters.reasoning.wiring import takeover_reason
from sardar.app.deps import clock, incident_command, require_writable, store
from sardar.domain.agent.trajectory import step as make_step
from sardar.domain.codec import iso, to_jsonable
from sardar.domain.errors import ForbiddenRole
from sardar.domain.events import EventType
from sardar.domain.incidents import HUMAN_ROLES

router = APIRouter(tags=["agent"])

Role = Annotated[str, Header(alias="X-Role")]
Actor = Annotated[str, Header(alias="X-Actor")]


def _trajectory(incident_id: str) -> dict:
    incident_command().get(incident_id)  # NOT_FOUND for an unknown incident, never another one
    history = store().history(incident_id)
    steps = [
        {**e.payload, "event_id": e.id, "actor": e.actor, "role": e.role, "recorded_at": iso(e.ts)}
        for e in history
        if e.type == EventType.AGENT_STEP
    ]
    guardrails = [
        {**e.payload, "event_id": e.id, "recorded_at": iso(e.ts)}
        for e in history
        if e.type == EventType.GUARDRAIL_TRIGGERED
    ]
    return {
        "incident_id": incident_id,
        "steps": steps,
        "guardrails": guardrails,
        "taken_over": takeover_reason(store(), incident_id),
        "tokens": sum(int(s.get("tokens_in", 0)) + int(s.get("tokens_out", 0)) for s in steps),
    }


@router.get("/incidents/{incident_id}/trajectory")
def get_trajectory(incident_id: str) -> dict:
    return _trajectory(incident_id)


class TakeoverBody(BaseModel):
    reason: str = Field(min_length=1, description="Why a human takes over; recorded in history")


@router.post("/incidents/{incident_id}/agent/takeover")
def takeover(incident_id: str, body: TakeoverBody, x_role: Role, x_actor: Actor) -> dict:
    require_writable()  # fail closed before anything else
    if x_role not in HUMAN_ROLES:
        raise ForbiddenRole(
            f"Role {x_role!r} may not take over from the agent",
            detail=f"requires a human role: {', '.join(sorted(HUMAN_ROLES))}",
        )
    current = _trajectory(incident_id)
    if current["taken_over"]:
        return current  # idempotent: a second takeover changes nothing
    number = max((int(s.get("step", 0)) for s in current["steps"]), default=0) + 1
    record = make_step(
        incident_id=incident_id,
        number=number,
        stage="takeover",
        inputs={"actor": x_actor, "role": x_role},
        summary=f"{x_actor} ({x_role}) took over: {body.reason}",
        result={"owner": x_actor},
        at=clock().now(),
    )
    incident_command().record(incident_id, EventType.AGENT_STEP, x_actor, x_role, to_jsonable(record))
    return _trajectory(incident_id)
