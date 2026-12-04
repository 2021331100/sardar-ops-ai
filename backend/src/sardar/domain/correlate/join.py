"""Join spans and logs for the failing window, and report every failed join as a gap.

Inputs are records in the CONTRACTS.md ``Span`` / ``LogLine`` field shape (dicts
or objects with those attributes). A failed join is never treated as "no
problem": it is listed in ``gaps`` so the operator sees what evidence is missing.

An *orphan* CLIENT span is a failing client call whose callee has no SERVER span
in the same trace. That is evidence the request never reached the callee, i.e.
the caller's own sidecar refused it (statement section 17, erratum #8).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .labels import normalise_service


def _get(rec: Any, name: str, default: Any = None) -> Any:
    if isinstance(rec, dict):
        return rec.get(name, default)
    return getattr(rec, name, default)


def _status(span: Any) -> int | None:
    value = (_get(span, "attributes") or {}).get("http.response.status_code")
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _failing(span: Any) -> bool:
    code = _status(span)
    return str(_get(span, "status_code", "")).upper() == "ERROR" or (code is not None and (code >= 500 or code == 429))


def callee_of(span: Any) -> str | None:
    attrs = _get(span, "attributes") or {}
    for key in ("upstream_cluster", "server.address", "peer.service"):
        name = normalise_service(attrs.get(key))
        if name:
            return name
    return normalise_service(attrs.get("span.name"))


@dataclass(frozen=True)
class FailingCall:
    trace_id: str
    client_span_id: str          # the record id of the CLIENT span (evidence)
    caller: str | None
    callee: str | None
    status: int | None
    response_flags: str | None
    reached_callee: bool
    log_ids: tuple[str, ...]
    callee_span_id: str | None = None      # the callee's own SERVER span, if the request reached it
    callee_status: int | None = None
    callee_flags: str | None = None


@dataclass
class CorrelationBundle:
    failing_calls: list[FailingCall] = field(default_factory=list)
    orphan_client_spans: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    joined_log_ids: list[str] = field(default_factory=list)

    def callee_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for c in self.failing_calls:
            if c.callee:
                counts[c.callee] = counts.get(c.callee, 0) + 1
        return counts

    def dominant_callee(self) -> str | None:
        return dominant(self.callee_counts())


def dominant(counts: dict[str, int]) -> str | None:
    """The single most frequent key, or None when empty or tied (do not force a match)."""
    top = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:2]
    if not top or (len(top) == 2 and top[0][1] == top[1][1]):
        return None
    return top[0][0]


def correlate(spans: list[Any], logs: list[Any]) -> CorrelationBundle:
    bundle = CorrelationBundle()
    by_trace: dict[str, list[Any]] = {}
    for sp in spans:
        tid = _get(sp, "trace_id")
        if tid:
            by_trace.setdefault(tid, []).append(sp)
        else:
            bundle.gaps.append(f"span {_get(sp, 'id')} has no trace_id and cannot be joined")

    logs_by_trace: dict[str, list[Any]] = {}
    for line in logs:
        tid = _get(line, "trace_id")
        if not tid:
            rid = (_get(line, "attrs") or {}).get("request_id")
            bundle.gaps.append(
                f"log {_get(line, 'id')} has no trace_id"
                + (f"; only request_id {rid} is available" if rid else " or request_id; it cannot be joined"))
            continue
        logs_by_trace.setdefault(tid, []).append(line)
        if tid not in by_trace:
            bundle.gaps.append(f"log {_get(line, 'id')} refers to trace {tid}, which has no spans (sampled out or broken traceparent)")

    for tid, trace_spans in by_trace.items():
        log_ids = tuple(_get(line, "id") for line in logs_by_trace.get(tid, []))
        for sp in trace_spans:
            if str(_get(sp, "kind", "")).upper() != "CLIENT" or not _failing(sp):
                continue
            callee = callee_of(sp)
            server = next((
                o for o in trace_spans
                if str(_get(o, "kind", "")).upper() == "SERVER"
                and (_get(o, "parent_span_id") == _get(sp, "span_id")
                     or (callee is not None and normalise_service(_get(o, "service")) == callee))
            ), None)
            reached = server is not None
            call = FailingCall(
                trace_id=tid, client_span_id=_get(sp, "id"), caller=normalise_service(_get(sp, "service")),
                callee=callee, status=_status(sp),
                response_flags=(_get(sp, "attributes") or {}).get("response_flags"),
                reached_callee=reached, log_ids=log_ids,
                callee_span_id=_get(server, "id") if server is not None else None,
                callee_status=_status(server) if server is not None else None,
                callee_flags=(_get(server, "attributes") or {}).get("response_flags") if server is not None else None)
            bundle.failing_calls.append(call)
            if not reached:
                bundle.orphan_client_spans.append(call.client_span_id)
            if callee is None:
                bundle.gaps.append(f"client span {call.client_span_id} names no callee")
        bundle.joined_log_ids.extend(log_ids)
    return bundle
