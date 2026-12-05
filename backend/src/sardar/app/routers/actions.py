"""Actions API (CONTRACTS §7, §9). Owner: Ebratul.

POST /incidents/{id}/actions (ActionCommand). Validation order: field -> identifiers -> idempotency
-> kill switch / role / approval -> state. A repeated idempotency key returns 200 {"outcome": "replayed",
"original": ...} with no second effect. A refusal is a 409 with its own code and is recorded.
`pset_final/examples/api/action-refused.json` is accepted as is (action/target are checked, never
substituted; role comes from X-Role).

POST /incidents/{id}/stop {reason, roll_back}: a human stops a running or stuck remediation (and rolls it back).
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Header
from pydantic import BaseModel, Field

from sardar.app.routers.plans import remediation, require_writable
from sardar.domain.types import ActionCommand

router = APIRouter(tags=["actions"])


class ActionRequest(BaseModel):
    plan_id: str = Field(min_length=1)
    action_id: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=1, max_length=200)
    actor: str | None = None
    action: str | None = Field(default=None, description="optional check: must match the stored action kind")
    target: str | None = Field(default=None, description="optional check: must match the stored target")
    dry_run: bool = False


@router.post("/incidents/{incident_id}/actions")
def execute(incident_id: str, body: ActionRequest, x_role: Annotated[str, Header(alias="X-Role")],
            x_actor: Annotated[str | None, Header(alias="X-Actor")] = None) -> dict:
    if not body.dry_run:
        require_writable()
    actor = body.actor or x_actor or "unknown"
    cmd = ActionCommand(incident_id, body.plan_id, body.action_id, actor, x_role, body.idempotency_key, body.dry_run)
    return remediation().remediation.execute(cmd, kind=body.action, target=body.target)


class StopRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)
    roll_back: bool = Field(default=False, description="also undo every step still in effect (approver roles)")


@router.post("/incidents/{incident_id}/stop")
def stop(incident_id: str, body: StopRequest, x_role: Annotated[str, Header(alias="X-Role")],
         x_actor: Annotated[str | None, Header(alias="X-Actor")] = None) -> dict:
    """Stop the remediation now: ESCALATED, pending approvals closed, an unmerged revert PR closed. With
    roll_back, the steps still in effect are undone newest first (a merged revert PR is reverted in Git).
    Resume and a new plan restart it."""
    require_writable()
    return remediation().remediation.stop(incident_id, body.reason, body.roll_back, x_actor or "unknown", x_role)
