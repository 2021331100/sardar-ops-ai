"""Verification, closure and resume (CONTRACTS §9). Owner: Ebratul.

POST /incidents/{id}/verification   cause removed + symptom resolved over the hold windows
GET  /incidents/{id}/verification   recorded verifications (newest last)
POST /incidents/{id}/closure        {recovery_note}; VERIFICATION_MISSING without a recovered verification
POST /incidents/{id}/resume         {reason}; ESCALATED -> PLANNING, escalation reason kept
"""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from sardar.app.routers.plans import Actor, Role, remediation, require_writable
from sardar.domain.events import EventType as E

router = APIRouter(tags=["verification"])


@router.post("/incidents/{incident_id}/verification")
def verify(incident_id: str, x_role: Role, x_actor: Actor) -> dict:
    require_writable()
    return remediation().verify.verify(incident_id, x_actor, x_role)


@router.get("/incidents/{incident_id}/verification")
def verifications(incident_id: str) -> list[dict]:
    svc = remediation().remediation
    svc.command.get(incident_id)
    return [{"type": e.type, "at": e.ts.isoformat(), "actor": e.actor, **e.payload}
            for e in svc.store.history(incident_id) if e.type in (E.RECOVERY_VERIFIED, E.VERIFICATION_FAILED)]


class Closure(BaseModel):
    recovery_note: str = Field(min_length=1)


@router.post("/incidents/{incident_id}/closure")
def close(incident_id: str, body: Closure, x_role: Role, x_actor: Actor) -> dict:
    require_writable()
    return remediation().verify.close(incident_id, body.recovery_note, x_actor, x_role)


class Resume(BaseModel):
    reason: str = Field(min_length=1)


@router.post("/incidents/{incident_id}/resume")
def resume(incident_id: str, body: Resume, x_role: Role, x_actor: Actor) -> dict:
    require_writable()
    return remediation().remediation.resume(incident_id, body.reason, x_actor, x_role)
