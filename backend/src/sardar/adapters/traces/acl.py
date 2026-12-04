"""Span ACL: fixture spans and OTLP/JSON traces -> the ``Span`` field shape.

Returns plain dicts with exactly the CONTRACTS.md ``Span`` field names
(``id, run_id, trace_id, span_id, parent_span_id, service, kind, status_code,
attributes``) so the ingest step can construct ``Span`` without further mapping.
"""

from __future__ import annotations

from sardar.adapters.traces.otlp import (
    SPAN_KIND,
    STATUS_CODE,
    attributes,
    normalise_attributes,
)


def enum_name(value, table: dict[int, str], prefix: str, default: str) -> str:
    """OTLP/JSON enums arrive as numbers (the spec) or as names (protobuf JSON, e.g. Tempo)."""
    if value is None or value == "":
        return default
    if isinstance(value, int) or (isinstance(value, str) and value.isdigit()):
        return table.get(int(value), default)
    name = str(value).upper().removeprefix(prefix)
    return name if name in table.values() else default


def from_fixture_span(rec: dict, run_id: str) -> dict:
    return {
        "id": rec["id"],
        "run_id": run_id,
        "trace_id": rec["trace_id"],
        "span_id": rec["span_id"],
        "parent_span_id": rec.get("parent_span_id") or None,
        "service": rec["service"],
        "kind": str(rec.get("span_kind") or rec.get("kind") or "UNSPECIFIED").upper(),
        "status_code": str(rec.get("status_code") or "UNSET").upper(),
        "attributes": normalise_attributes(rec.get("attributes") or {}),
    }


def _duration(sp: dict) -> dict:
    """``duration_ms`` from the span's start and end, when both are present (latency evidence)."""
    try:
        start, end = int(sp.get("startTimeUnixNano")), int(sp.get("endTimeUnixNano"))
    except (TypeError, ValueError):
        return {}
    return {"duration_ms": round((end - start) / 1_000_000, 3)} if end >= start else {}


def from_otlp_traces(payload: dict, run_id: str) -> list[dict]:
    spans: list[dict] = []
    for rs in payload.get("resourceSpans", []):
        resource = attributes(rs.get("resource", {}).get("attributes"))
        service = resource.get("service.name")
        for ss in rs.get("scopeSpans", []):
            for sp in ss.get("spans", []):
                attrs = attributes(sp.get("attributes"))
                spans.append({
                    "id": f"SPN-{sp['spanId']}",
                    "run_id": run_id,
                    "trace_id": sp.get("traceId") or None,
                    "span_id": sp["spanId"],
                    "parent_span_id": sp.get("parentSpanId") or None,
                    "service": service,
                    "kind": enum_name(sp.get("kind"), SPAN_KIND, "SPAN_KIND_", "UNSPECIFIED"),
                    "status_code": enum_name(
                        (sp.get("status") or {}).get("code"), STATUS_CODE, "STATUS_CODE_", "UNSET"
                    ),
                    "attributes": {**attrs, "span.name": sp.get("name"),
                                   "start_unix_nano": sp.get("startTimeUnixNano"),
                                   **_duration(sp)},
                })
    return spans


def normalise_spans(data: dict, run_id: str) -> list[dict]:
    """Pick whichever span shape the fixture carries."""
    if "trace_spans" in data:
        return [from_fixture_span(r, run_id) for r in data["trace_spans"]]
    otlp = (data.get("otlp") or {}).get("traces")
    return from_otlp_traces(otlp, run_id) if otlp else []
