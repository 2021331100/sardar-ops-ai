"""Approvals API (CONTRACTS §9). Owner: Ebratul.

POST /incidents/{id}/approvals {action_id, decision: approve|reject|escalate, rationale}
GET  /approvals?state=pending
An approval covers one action with its exact args; changed args need a new approval. Only the roles in
safety.yaml `approvals.approver_roles` may decide (FORBIDDEN_ROLE otherwise). Timeouts escalate.
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from sardar.app.routers.plans import Actor, Role, remediation, require_writable
from sardar.domain.codec import to_jsonable

router = APIRouter(tags=["approvals"])


class ApprovalDecision(BaseModel):
    action_id: str
    decision: Literal["approve", "reject", "escalate"]
    rationale: str = Field(min_length=1)


@router.post("/incidents/{incident_id}/approvals")
def decide(incident_id: str, body: ApprovalDecision, x_role: Role, x_actor: Actor) -> dict:
    require_writable()
    return remediation().remediation.decide(incident_id, body.action_id, body.decision, body.rationale,
                                            x_actor, x_role)


@router.get("/approvals")
def list_approvals(state: Literal["pending", "approved", "rejected", "timed_out"] | None = "pending") -> list[dict]:
    svc = remediation().remediation
    if state == "pending":
        return svc.pending_approvals()
    return [to_jsonable(r) for r in svc.repo.approvals(state)]
