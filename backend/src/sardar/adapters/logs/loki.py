"""Live LogQuery over Grafana Loki (owner: Omi). Statement section 19: swap live by config.

``config/adapters.yaml: ports.logs: loki`` selects it; ``LOKI_URL`` (default
http://localhost:3100) points at the organizer stack's Loki, which receives OTLP logs.

Loki's answer is turned back into OTLP log records and passed through the same ACL as
fixture logs (``from_otlp_logs``), so ids, levels and attribute names are identical in
both modes. Calls go through the shared ``logs.loki`` circuit breaker; when Loki is down
or the breaker is open, the stored evidence answers and ``describe_query`` says so.
Every live answer is also written to the evidence store, so a cited record opens later.
"""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any

import httpx

from sardar.adapters.logs.acl import from_otlp_logs
from sardar.adapters.resilience import BreakerOpen
from sardar.adapters.resilience import breaker as shared_breaker
from sardar.domain.types import LogLine

DEFAULT_URL = "http://localhost:3100"
LIMIT = 5000
# Loki turns dots into underscores in label names; these carry the OTLP fields back
_LEVEL_LABELS = ("severity_text", "detected_level", "level")
_SKIP = {"service_name", "trace_id", "span_id", *_LEVEL_LABELS}


def _ns(t: datetime) -> str:
    return str(int(t.timestamp() * 1_000_000_000))


def _quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def logql(service: str | None = None, trace_id: str | None = None, request_id: str | None = None) -> str:
    query = "{service_name=" + _quote(service) + "}" if service else '{service_name=~".+"}'
    if trace_id:
        query += " | trace_id=" + _quote(trace_id)
    if request_id:
        query += " |= " + _quote(request_id)
    return query


def to_otlp(payload: dict) -> dict:
    """Loki ``query_range`` streams -> an OTLP/JSON logs payload."""
    resource_logs = []
    for stream in (payload.get("data") or {}).get("result", []) or []:
        labels: dict[str, Any] = dict(stream.get("stream") or {})
        records = []
        for value in stream.get("values", []) or []:
            ts, line = value[0], value[1]
            meta = dict(labels)
            if len(value) > 2 and isinstance(value[2], dict):  # categorize-labels encoding
                meta.update(value[2].get("structuredMetadata") or {})
            level = next((meta[k] for k in _LEVEL_LABELS if meta.get(k)), "")
            records.append(
                {
                    "timeUnixNano": ts,
                    "severityText": level,
                    "traceId": meta.get("trace_id") or "",
                    "body": {"stringValue": line},
                    "attributes": [
                        {"key": k, "value": {"stringValue": str(v)}}
                        for k, v in meta.items()
                        if k not in _SKIP
                    ],
                }
            )
        resource = [{"key": "service.name", "value": {"stringValue": labels.get("service_name", "")}}]
        resource_logs.append({"resource": {"attributes": resource}, "scopeLogs": [{"logRecords": records}]})
    return {"resourceLogs": resource_logs}


class LokiLogQuery:
    def __init__(
        self,
        base_url: str | None = None,
        *,
        fallback: Any | None = None,
        client: httpx.Client | None = None,
        timeout: float = 10.0,
    ) -> None:
        self.base_url = (base_url or os.environ.get("LOKI_URL") or DEFAULT_URL).rstrip("/")
        self.fallback = fallback
        self.client = client or httpx.Client(timeout=timeout)
        self.breaker = shared_breaker("logs.loki")
        self.last_error: str | None = None
        self.limit_note: str | None = None  # set when the last answer was cut at LIMIT

    def _get(self, query: str, start: datetime, end: datetime) -> dict:
        r = self.client.get(
            f"{self.base_url}/loki/api/v1/query_range",
            params={
                "query": query,
                "start": _ns(start),
                "end": _ns(end),
                "limit": LIMIT,
                # newest first: when the limit cuts, the end of the window (where the failure is) stays
                "direction": "backward",
            },
            headers={"X-Loki-Response-Encoding-Flags": "categorize-labels"},
        )
        r.raise_for_status()
        return r.json()

    def search(
        self,
        run_id: str,
        start: datetime,
        end: datetime,
        *,
        service: str | None = None,
        trace_id: str | None = None,
        request_id: str | None = None,
    ) -> list[LogLine]:
        query = logql(service, trace_id, request_id)
        try:
            payload = self.breaker.call(self._get, query, start, end)
        except (BreakerOpen, httpx.HTTPError, ValueError) as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            if self.fallback is None:
                return []
            return self.fallback.search(
                run_id, start, end, service=service, trace_id=trace_id, request_id=request_id
            )
        self.last_error = None
        lines = [LogLine(**d) for d in from_otlp_logs(to_otlp(payload), run_id)]
        self.limit_note = (
            f"Loki answered the {LIMIT}-line limit; only the newest {LIMIT} lines of the window were read"
            if len(lines) >= LIMIT
            else None
        )
        if lines and hasattr(self.fallback, "store_logs"):
            self.fallback.store_logs(lines)  # a cited live record must open later (evidence links)
        return sorted(lines, key=lambda x: (x.ts is None, x.ts, x.id))

    def get(self, run_id: str | None, log_id: str) -> LogLine | None:
        # a live record is found again through the stored copy the incident cited
        return self.fallback.get(run_id, log_id) if self.fallback is not None else None

    def describe_query(self, **kw) -> str:
        text = f"LogQL {logql(kw.get('service'), kw.get('trace_id'), kw.get('request_id'))} @ {self.base_url}"
        if self.last_error:
            text += f" (Loki unavailable: {self.last_error}; served from the evidence store)"
        elif self.limit_note:
            text += f" ({self.limit_note})"
        return text
