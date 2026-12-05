"""Autonomy and kill switch (CONTRACTS §9, R15). Owner: Ebratul.

GET  /controls/autonomy      global level, kill switch, per-incident and per-action levels, budgets, history,
                             and the remediation path (adapters.yaml ports.remediation: simulated | git_pr)
PUT  /controls/autonomy      {level, reason, incident_id?, action_kind?}; only platform/sre raise a level
POST /controls/kill-switch   {on, reason}; every incident is L0 before its next step
"""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from sardar.adapters.remediation.jobs import remediation_mode
from sardar.app.config import load_yaml
from sardar.app.routers.plans import Actor, Role, remediation, require_writable

router = APIRouter(tags=["controls"])


def _view() -> dict:
    svc = remediation().remediation
    p = svc.policy()
    cfg = svc.config
    return {**p.snapshot(), "history": list(reversed(p.history[-50:])),
            "tools": {k: list(v) for k, v in cfg.tools.items()},
            "limits": {"max_actions_per_hour": cfg.max_actions_per_hour,
                       "approval_timeout_minutes": cfg.approval_timeout_minutes,
                       "human_change_hold_minutes": cfg.human_change_hold_minutes,
                       "max_identical_plans": cfg.max_identical_plans,
                       "stuck_executing_minutes": cfg.stuck_executing_minutes,
                       "stuck_verifying_minutes": cfg.stuck_verifying_minutes},
            "roles": {"approvers": list(cfg.approver_roles), "autonomy": list(cfg.autonomy_roles)},
            "agent_budgets": (load_yaml("agent") or {}).get("budgets", {}),
            "remediation_mode": remediation_mode()}


@router.get("/controls/autonomy")
def get_autonomy() -> dict:
    return _view()


class AutonomyChange(BaseModel):
    level: str = Field(pattern="^L[0-3]$")
    reason: str = Field(min_length=1)
    incident_id: str | None = None
    action_kind: str | None = None


@router.put("/controls/autonomy")
def put_autonomy(body: AutonomyChange, x_role: Role, x_actor: Actor) -> dict:
    require_writable()
    remediation().remediation.set_autonomy(body.level, x_actor, x_role, body.reason, body.incident_id,
                                           body.action_kind)
    return _view()


class KillSwitch(BaseModel):
    on: bool
    reason: str = Field(min_length=1)


@router.post("/controls/kill-switch")
def kill_switch(body: KillSwitch, x_role: Role, x_actor: Actor) -> dict:
    require_writable()
    remediation().remediation.set_kill_switch(body.on, x_actor, x_role, body.reason)
    return _view()
