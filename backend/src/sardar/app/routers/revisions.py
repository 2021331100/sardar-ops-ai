"""Revisions and changes API (owner: Omi): GET /revisions?path, GET /changes?run_id."""

from __future__ import annotations

from fastapi import APIRouter

from sardar.app.routers.evidence import evidence_repo
from sardar.domain.codec import to_jsonable
from sardar.domain.errors import NotFound

router = APIRouter(tags=["revisions"])


@router.get("/revisions")
def revisions(path: str, run_id: str | None = None) -> list[dict]:
    rows = evidence_repo().changes().revisions(path, run_id)
    if not rows:
        raise NotFound(f"No revisions of {path!r}", detail="no change event touches this path")
    return [to_jsonable(c) for c in rows]


@router.get("/changes")
def changes(run_id: str) -> dict:
    source = evidence_repo().changes(run_id)
    return {
        "run_id": run_id,
        "sources_searched": source.searched_sources(),
        "changes": [to_jsonable(c) for c in source.all_for_run(run_id)],
    }
