"""Evidence API (owner: Omi): GET /evidence/{kind}/{id}.

Returns the stored record and the query that finds it. An unknown id is NOT_FOUND:
a different record is never substituted.
"""

from __future__ import annotations

from fastapi import APIRouter

from sardar.adapters.logs.evidence import EvidenceRepo
from sardar.app.config import settings
from sardar.domain.codec import to_jsonable
from sardar.domain.errors import NotFound, ValidationFailed

router = APIRouter(tags=["evidence"])

KINDS = ("log", "span", "change", "metric")


def evidence_repo() -> EvidenceRepo:
    return EvidenceRepo(settings().db_path)


@router.get("/evidence/{kind}/{record_id}")
def get_evidence(kind: str, record_id: str, run_id: str | None = None) -> dict:
    if kind not in KINDS:
        raise ValidationFailed(f"Unknown evidence kind {kind!r}", detail=f"kind must be one of {list(KINDS)}")
    if kind == "metric":
        raise NotFound(
            f"Metric {record_id} is not served here",
            detail="metric samples are served by GET /observations (MetricsQuery)",
        )
    found = evidence_repo().open_record(kind, record_id, run_id)
    if found is None:
        scope = f" in run {run_id}" if run_id else ""
        raise NotFound(
            f"No {kind} record {record_id!r}{scope}", detail="the id does not exist in the evidence store"
        )
    record, query = found
    return {"kind": kind, "id": record_id, "record": to_jsonable(record), "query": query}
