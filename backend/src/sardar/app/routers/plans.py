"""Plans API (CONTRACTS §9). Owner: Ebratul.

POST /incidents/{id}/plans   build the ladder plan, run the safety chain, route the incident
GET  /incidents/{id}/plans   every plan with actions, guard decisions and approval state
GET  /plans/{id}             one plan
PUT  /plans/{id}             human edit -> new plan (edited_from), recorded as a correction

`remediation()` is the shared wiring for Ebratul's routers (one service per DB path).
"""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Header
from pydantic import BaseModel, Field

from sardar.adapters.remediation.factory import Services, build, fixtures_root
from sardar.app import deps
from sardar.app.config import load_yaml, settings
from sardar.domain.errors import DegradedReadOnly

router = APIRouter(tags=["plans"])

Role = Annotated[str, Header(alias="X-Role")]
Actor = Annotated[str, Header(alias="X-Actor")]

_services: dict[str, Services] = {}


def remediation() -> Services:
    s = settings()
    key = str(s.db_path)
    if key not in _services:
        _services[key] = build(
            db_path=s.db_path, fixtures=fixtures_root(s.fixtures_dir, s.repo_root), safety_raw=load_yaml("safety"),
            slo_raw=load_yaml("slo"), command=deps.incident_command(), store=deps.store(), clock=deps.clock(),
        )
    return _services[key]


def require_writable() -> None:
    if not deps.store().healthy():
        raise DegradedReadOnly("Store unavailable: writes are disabled", detail="reads still work; retry later")


class PlanRequest(BaseModel):
    created_by: str = Field(default="rules", description="rules | llm | operator")


@router.post("/incidents/{incident_id}/plans")
def propose_plan(incident_id: str, x_role: Role, x_actor: Actor, body: PlanRequest | None = None) -> dict:
    require_writable()
    return remediation().remediation.propose(incident_id, x_actor, x_role, (body or PlanRequest()).created_by)


@router.get("/incidents/{incident_id}/plans")
def list_plans(incident_id: str) -> list[dict]:
    return remediation().remediation.plans(incident_id)


@router.get("/plans/{plan_id}")
def get_plan(plan_id: str) -> dict:
    from sardar.domain.remediation.service import plan_doc

    return plan_doc(remediation().remediation.get_plan(plan_id))


class ActionEdit(BaseModel):
    action_id: str
    args: dict[str, Any] | None = None
    remove: bool = False


class PlanEdit(BaseModel):
    actions: list[ActionEdit] = Field(min_length=1)
    rationale: str = Field(min_length=1, description="Why the plan changed; recorded as a correction")


@router.put("/plans/{plan_id}")
def edit_plan(plan_id: str, body: PlanEdit, x_role: Role, x_actor: Actor) -> dict:
    require_writable()
    return remediation().remediation.edit(plan_id, [a.model_dump() for a in body.actions], body.rationale,
                                          x_actor, x_role)
