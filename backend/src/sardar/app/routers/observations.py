"""Stored telemetry of a run (CONTRACTS §9). Owner: Milon.

GET /observations?run_id&kind=requests|metrics|counters&start&end&limit&offset

Gaps come back as ``value: null``; they are never filled with zero.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Query

from sardar.app.routers.slo import observe_store, run_or_404
from sardar.domain.codec import to_jsonable

router = APIRouter(tags=["observations"])


def _utc(value: datetime | None) -> datetime | None:
    """A start or end given without an offset is read as UTC (stored windows are offset-aware)."""
    return value if value is None or value.tzinfo is not None else value.replace(tzinfo=UTC)


def _in(ts_start: datetime, ts_end: datetime, start: datetime | None, end: datetime | None) -> bool:
    return (start is None or ts_end > start) and (end is None or ts_start < end)


@router.get("/observations")
def list_observations(
    run_id: str,
    kind: Literal["requests", "metrics", "counters"] = "requests",
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = Query(200, ge=1, le=5000),
    offset: int = Query(0, ge=0),
) -> dict:
    run_or_404(run_id)
    start, end = _utc(start), _utc(end)
    obs = observe_store()
    if kind == "requests":
        rows = obs.page_requests(run_id, start, end, limit, offset)
        total = obs.count(run_id)["request_observations"]
        return {"run_id": run_id, "kind": kind, "total": total, "items": to_jsonable(rows)}
    if kind == "metrics":
        rows = [m for m in obs.all_samples(run_id) if _in(m.window_start, m.window_end, start, end)]
        return {"run_id": run_id, "kind": kind, "total": len(rows), "items": to_jsonable(rows[offset:offset + limit])}
    data = obs.counters(run_id)
    if data is None:
        return {"run_id": run_id, "kind": kind, "total": 0, "items": []}
    timeline, series = data
    items = [{"series_no": n, "name": s.name, "labels": s.labels, "kind": s.kind,
              "points": len(s.values), "gaps": sum(v is None for v in s.values)}
             for n, s in enumerate(series, start=1)]
    return {"run_id": run_id, "kind": kind, "total": len(items), "start": to_jsonable(timeline.start),
            "step_seconds": timeline.step_seconds, "items": items[offset:offset + limit]}
