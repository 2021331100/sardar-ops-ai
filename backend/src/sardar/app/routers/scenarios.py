"""Scenarios, replay runs and budgets (CONTRACTS §9). Owner: Milon.

GET /scenarios?seed, POST /scenarios/{id}/replay {seed?, reading?}, GET /runs?scenario,
GET /runs/{run_id}, GET /budgets.

The scenario list is read from the fixture indexes (fixtures/index.json and
advanced/index.json), never hard-coded. A replay is always a new run; earlier runs stay.
"""
from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Header
from pydantic import BaseModel, Field

from sardar.adapters.ingest.replay import ReplayService
from sardar.app.deps import fixture_reading, store
from sardar.app.routers.slo import observe_store, require_role, require_writable, run_or_404
from sardar.domain.codec import to_jsonable
from sardar.domain.incidents import ALL_ROLES

router = APIRouter(tags=["scenarios"])

Role = Annotated[str, Header(alias="X-Role")]
Actor = Annotated[str, Header(alias="X-Actor")]


def replay_service() -> ReplayService:
    return ReplayService(observe_store(), store())


def _run_summary(doc: dict) -> dict:
    return {k: doc[k] for k in ("id", "scenario", "title", "part", "seed", "reading", "window_start",
                                "window_end", "sim_now", "created_at", "created_by", "counts")}


@router.get("/scenarios")
def list_scenarios(seed: int | None = None) -> list[dict]:
    runs = observe_store().list_runs()
    out = []
    for s in replay_service().scenarios(seed):
        mine = [r for r in runs if r["scenario"] == s.id]
        out.append({"id": s.id, "title": s.title, "part": s.part, "file": s.file,
                    "requirements": list(s.requirements), "counts": s.counts,
                    "runs": len(mine), "last_run": _run_summary(mine[0]) if mine else None})
    return out


class ReplayRequest(BaseModel):
    seed: int | None = Field(default=None, ge=0, description="regenerate fixtures with this seed first")
    reading: Literal["corrected", "part1"] | None = None


@router.post("/scenarios/{scenario_id}/replay", status_code=201)
def replay(scenario_id: str, x_role: Role, x_actor: Actor, body: ReplayRequest | None = None) -> dict:
    require_role(x_role, set(ALL_ROLES), "replay a scenario")
    require_writable()
    body = body or ReplayRequest()
    doc = replay_service().replay(scenario_id, seed=body.seed, reading=body.reading or fixture_reading(),
                                  actor=x_actor, role=x_role)
    return _run_summary(doc) | {"job": "run_pipeline queued; an incident opens only if Observe finds an anomaly"}


@router.get("/runs")
def list_runs(scenario: str | None = None) -> list[dict]:
    return [_run_summary(r) for r in observe_store().list_runs(scenario)]


@router.get("/runs/{run_id}")
def get_run(run_id: str) -> dict:
    doc = run_or_404(run_id)
    incidents = [{"id": i.id, "signature": i.signature, "status": i.status.value, "severity": i.severity.value}
                 for i in store().list_incidents() if i.run_id == run_id]
    return _run_summary(doc) | {"context": doc["context"], "stored": observe_store().count(run_id),
                                "incidents": incidents}


@router.get("/budgets")
def budgets() -> dict:
    """Error budget each incident consumed (engineering-manager view)."""
    rows = []
    for inc in store().list_incidents():
        sli = inc.sli
        consumed = inc.budget_consumed if inc.budget_consumed is not None else (sli.budget_consumed if sli else None)
        total = sli.budget_total if sli else None
        rows.append({
            "incident_id": inc.id, "service": inc.service, "run_id": inc.run_id, "status": inc.status.value,
            "severity": inc.severity.value, "opened_at": to_jsonable(inc.opened_at),
            "budget_consumed": consumed, "budget_total": total,
            "share_of_budget": consumed / total if consumed is not None and total else None,
            "config_version": sli.config_version if sli else None,
        })
    rows.sort(key=lambda r: -(r["budget_consumed"] or 0))
    by_service: dict[str, float] = {}
    for r in rows:
        by_service[r["service"]] = by_service.get(r["service"], 0.0) + (r["budget_consumed"] or 0.0)
    return {"incidents": rows, "by_service": by_service}
