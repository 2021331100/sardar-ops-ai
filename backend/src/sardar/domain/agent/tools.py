"""Read tools the agent may call, built on the evidence ports (owner: Omi).

Each tool returns ``(result, evidence_ids)``. Results are trimmed records; free text
(messages, attributes) stays in fields the prompt builder wraps as untrusted data.
"""

from __future__ import annotations

from datetime import datetime

from ..ports import ChangeEventSource, LogQuery, MetricsQuery, TraceQuery

_LIMIT = 25


def build_read_tools(
    run_id: str,
    start: datetime,
    end: datetime,
    lookback: datetime,
    logs: LogQuery,
    traces: TraceQuery,
    changes: ChangeEventSource,
    metrics: MetricsQuery | None = None,
) -> dict:
    def list_changes(args: dict):
        rows = changes.list_changes(run_id, lookback, end, args.get("sources") or None)
        out = [
            {
                "id": c.id,
                "source": c.source,
                "object": f"{c.object_kind}/{c.object_name}",
                "field": c.field,
                "previous": c.previous,
                "current": c.current,
                "author": c.author,
                "actor_type": c.actor_type,
                "message": c.message or "",
                "at": c.at,
            }
            for c in rows[:_LIMIT]
        ]
        return out, [c["id"] for c in out]

    def get_revision(args: dict):
        c = changes.get(run_id, str(args.get("id", "")))
        if c is None:
            return {"error": f"no change {args.get('id')!r}"}, []
        return {
            "id": c.id,
            "path": c.path,
            "sha": c.sha,
            "field": c.field,
            "previous": c.previous,
            "current": c.current,
            "message": c.message or "",
            "merged_by": c.merged_by,
        }, [c.id]

    def query_logs(args: dict):
        rows = logs.search(run_id, start, end, service=args.get("service"), trace_id=args.get("trace_id"))
        out = [
            {
                "id": x.id,
                "service": x.service,
                "level": x.level,
                "message": x.message,
                "response_flags": x.attrs.get("response_flags"),
                "trace_id": x.trace_id,
            }
            for x in rows[:_LIMIT]
        ]
        return out, [x["id"] for x in out]

    def get_trace(args: dict):
        rows = traces.trace(run_id, str(args.get("trace_id", "")))
        out = [
            {
                "id": s.id,
                "service": s.service,
                "kind": s.kind,
                "status": s.status_code,
                "attributes": s.attributes,
            }
            for s in rows[:_LIMIT]
        ]
        return out, [s["id"] for s in out]

    def query_metrics(args: dict):
        if metrics is None:
            return {"error": "no metrics source is configured"}, []
        rows = metrics.series(run_id, str(args.get("name", "")), dict(args.get("match") or {}), start, end)
        out = [{"id": m.id, "name": m.name, "labels": m.labels, "value": m.value} for m in rows[-_LIMIT:]]
        return out, [m["id"] for m in out]

    return {
        "list_changes": list_changes,
        "get_revision": get_revision,
        "query_logs": query_logs,
        "get_trace": get_trace,
        "query_metrics": query_metrics,
    }
