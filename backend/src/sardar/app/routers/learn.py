"""Learn API (R14, owner: Omi): calibration, operator corrections and the post-incident review.

GET  /learn/calibration        stored calibration runs, newest first
POST /learn/calibration        measure now over the labelled fixtures (human role, fail closed)
GET  /learn/corrections        every correction, its rule, and the decisions the rule changed
GET  /incidents/{id}/review    post-incident review as markdown
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Header
from fastapi.responses import PlainTextResponse

from sardar.adapters.reasoning.calibrate import calibrate
from sardar.adapters.reasoning.learning_store import LearningStore
from sardar.adapters.remediation.factory import fixtures_root
from sardar.app.config import REPO_ROOT, load_yaml, settings
from sardar.app.deps import clock, incident_command, require_writable, store
from sardar.domain.codec import iso
from sardar.domain.errors import ForbiddenRole
from sardar.domain.events import EventType
from sardar.domain.incidents import HUMAN_ROLES
from sardar.domain.learn.review import render_review

router = APIRouter(tags=["learn"])

Role = Annotated[str, Header(alias="X-Role")]
Actor = Annotated[str, Header(alias="X-Actor")]


def _learning() -> LearningStore:
    return LearningStore(settings().db_path)


@router.get("/learn/calibration")
def get_calibration() -> list[dict]:
    return _learning().calibrations()


@router.post("/learn/calibration")
def run_calibration(x_role: Role, x_actor: Actor, seed: int | None = None) -> dict:
    require_writable()
    if x_role not in HUMAN_ROLES:
        raise ForbiddenRole(
            f"Role {x_role!r} may not start a calibration run",
            detail=f"requires a human role: {', '.join(sorted(HUMAN_ROLES))}",
        )
    s = settings()
    cfg = load_yaml("agent")
    results = calibrate(
        fixtures_root(s.fixtures_dir, s.repo_root),
        cfg.get("calibration", {}).get("cases", []),
        REPO_ROOT,
        cfg.get("attribution", {}),
    )
    label = f"measured, seed {seed}" if seed is not None else "measured, organizer fixtures"
    rid = _learning().add_calibration(seed=seed, label=label, results=results, at=clock().now())
    return next(r for r in _learning().calibrations() if r["id"] == rid)


def _applications() -> dict[str, list[dict]]:
    """learning_applied events across all incidents, grouped by correction id."""
    out: dict[str, list[dict]] = {}
    after = 0
    while True:
        page = store().stream(after_seq=after, limit=500)
        if not page:
            return out
        for e in page:
            if e.type == EventType.LEARNING_APPLIED:
                out.setdefault(str(e.payload.get("correction_id")), []).append(
                    {
                        "incident_id": e.entity_id,
                        "decision": e.payload.get("decision"),
                        "before": e.payload.get("before"),
                        "after": e.payload.get("after"),
                        "at": iso(e.ts),
                    }
                )
        after = page[-1].seq or after


@router.get("/learn/corrections")
def get_corrections() -> list[dict]:
    applied = _applications()
    return [{**c, "applied": applied.get(c["id"], [])} for c in _learning().corrections()]


@router.get("/incidents/{incident_id}/review", response_class=PlainTextResponse)
def get_review(incident_id: str) -> str:
    incident = incident_command().get(incident_id)  # NOT_FOUND for an unknown id
    return render_review(incident, store().history(incident_id))
