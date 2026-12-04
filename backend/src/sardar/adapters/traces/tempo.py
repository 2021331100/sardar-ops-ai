"""Live TraceQuery over Grafana Tempo (owner: Omi). Statement section 19: swap live by config.

``config/adapters.yaml: ports.traces: tempo`` selects it; ``TEMPO_URL`` (default
http://localhost:3200) points at the organizer stack's Tempo.

``search`` runs a TraceQL query on ``/api/search`` and fetches each trace from
``/api/traces/{id}``; the OTLP/JSON answer passes through the same ACL as fixture traces
(``from_otlp_traces``). Tempo may encode ids in base64; they are turned into hex here.
Calls go through the shared ``traces.tempo`` circuit breaker; when Tempo is down or the
breaker is open, the stored evidence answers and ``describe_query`` says so.
Every live answer is also written to the evidence store, so a cited record opens later.
"""

from __future__ import annotations

import base64
import binascii
import os
import re
from datetime import datetime
from typing import Any

import httpx

from sardar.adapters.resilience import BreakerOpen
from sardar.adapters.resilience import breaker as shared_breaker
from sardar.adapters.traces.acl import from_otlp_traces
from sardar.domain.types import Span

DEFAULT_URL = "http://localhost:3200"
LIMIT = 100  # traces fetched per search; failing traces are searched first
_HEX = re.compile(r"^[0-9a-fA-F]+$")


def hex_id(value: str | None, size: int) -> str | None:
    """Hex as is; base64 (Tempo's JSON encoding of bytes) decoded to hex."""
    if not value:
        return None
    if len(value) == size * 2 and _HEX.match(value):
        return value.lower()
    try:
        raw = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        return value
    return raw.hex() if len(raw) == size else value


def traceql(service: str | None = None, status: str | None = None) -> str:
    parts = []
    if service:
        parts.append('resource.service.name = "' + service.replace('"', '\\"') + '"')
    if status:
        parts.append(f"status = {status.lower()}")
    return "{ " + " && ".join(parts) + " }" if parts else "{ }"


def _resource_spans(payload: dict) -> list[dict]:
    if "trace" in payload:  # /api/v2/traces
        payload = payload["trace"] or {}
    return list(payload.get("resourceSpans") or payload.get("batches") or [])


def _normalise_ids(resource_spans: list[dict]) -> list[dict]:
    for rs in resource_spans:
        for ss in rs.get("scopeSpans") or rs.get("instrumentationLibrarySpans") or []:
            for sp in ss.get("spans", []):
                sp["traceId"] = hex_id(sp.get("traceId"), 16)
                sp["spanId"] = hex_id(sp.get("spanId"), 8)
                sp["parentSpanId"] = hex_id(sp.get("parentSpanId"), 8) or ""
        if "instrumentationLibrarySpans" in rs and "scopeSpans" not in rs:
            rs["scopeSpans"] = rs.pop("instrumentationLibrarySpans")
    return resource_spans


class TempoTraceQuery:
    def __init__(
        self,
        base_url: str | None = None,
        *,
        fallback: Any | None = None,
        client: httpx.Client | None = None,
        timeout: float = 10.0,
    ) -> None:
        self.base_url = (base_url or os.environ.get("TEMPO_URL") or DEFAULT_URL).rstrip("/")
        self.fallback = fallback
        self.client = client or httpx.Client(timeout=timeout)
        self.breaker = shared_breaker("traces.tempo")
        self.last_error: str | None = None
        self.limit_note: str | None = None  # set when the last search was cut at LIMIT

    def _json(self, path: str, params: dict | None = None) -> dict:
        r = self.client.get(f"{self.base_url}{path}", params=params)
        r.raise_for_status()
        return r.json()

    def _fetch(self, run_id: str, trace_id: str) -> list[Span]:
        payload = self.breaker.call(self._json, f"/api/traces/{trace_id}")
        otlp = {"resourceSpans": _normalise_ids(_resource_spans(payload))}
        spans = [Span(**d) for d in from_otlp_traces(otlp, run_id)]
        if spans and hasattr(self.fallback, "store_spans"):
            self.fallback.store_spans(spans)  # a cited live record must open later (evidence links)
        return spans

    def trace(self, run_id: str, trace_id: str) -> list[Span]:
        try:
            spans = self._fetch(run_id, trace_id)
        except (BreakerOpen, httpx.HTTPError, ValueError) as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            return self.fallback.trace(run_id, trace_id) if self.fallback is not None else []
        self.last_error = None
        return spans

    def search(
        self,
        run_id: str,
        start: datetime,
        end: datetime,
        *,
        status: str | None = None,
        service: str | None = None,
    ) -> list[Span]:
        def ids(q_status: str | None, limit: int) -> list[str]:
            params = {"q": traceql(service, q_status), "start": int(start.timestamp()),
                      "end": int(end.timestamp()), "limit": limit}
            found = self.breaker.call(self._json, "/api/search", params)
            return [t for t in (hex_id(x.get("traceID"), 16) for x in found.get("traces", []) or []) if t]

        try:
            # failing traces first, so a sample of a busy window cannot miss them
            trace_ids = ids(status or "error", LIMIT)
            cut = len(trace_ids) >= LIMIT
            if status is None and not cut:
                rest = [t for t in ids(None, LIMIT) if t not in trace_ids]
                room = LIMIT - len(trace_ids)
                cut = len(rest) > room
                trace_ids += rest[:room]
            spans: list[Span] = []
            for trace_id in trace_ids:
                spans.extend(self._fetch(run_id, trace_id))
        except (BreakerOpen, httpx.HTTPError, ValueError) as exc:
            self.last_error = f"{type(exc).__name__}: {exc}"
            self.limit_note = None
            if self.fallback is None:
                return []
            return self.fallback.search(run_id, start, end, status=status, service=service)
        self.last_error = None
        self.limit_note = (
            f"Tempo search was cut at {LIMIT} traces (failing traces first); later traces were not read"
            if cut
            else None
        )
        return spans

    def get(self, run_id: str | None, span_id: str) -> Span | None:
        return self.fallback.get(run_id, span_id) if self.fallback is not None else None

    def describe_query(self, **kw) -> str:
        text = f"TraceQL {traceql(kw.get('service'), kw.get('status'))} @ {self.base_url}"
        if self.last_error:
            text += f" (Tempo unavailable: {self.last_error}; served from the evidence store)"
        elif self.limit_note:
            text += f" ({self.limit_note})"
        return text
