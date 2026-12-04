"""The platform's own telemetry (R13). Owner: Sagor.

Everyone uses `span()` for stages, tool calls and LLM calls:
    from sardar.app.telemetry import span
    with span("tool.query_metrics", incident_id=..., run_id=...):
        ...
Naming: `stage.<name>` (runner), `job.<topic>` (worker), `tool.<name>`, `llm.<call>`, `http <METHOD> <route>`.

What each process emits (call `setup(process)` once at start; the API and the worker do):
- Traces: OpenTelemetry SDK. Finished spans go to the `platform_spans` table (batched, shared by all processes, shown
  on /platform) and, when OTEL_EXPORTER_OTLP_ENDPOINT is set and the OTLP exporter is installed, to a
  collector too (pset_final/stack/otel-collector.yaml). SARDAR_OTEL_CONSOLE=1 also prints them.
- Metrics: OTel instruments (api.requests, api.latency_ms, jobs) exported over OTLP when configured; the
  same numbers are recorded to `api_requests` so request rate, availability and p95 are platform-wide
  across both instances without a collector.
- Logs: one JSON line per record on stderr with trace_id and span_id, so a log line joins its trace.
Telemetry never breaks a request: a failed flush is dropped and counted.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from opentelemetry import metrics, trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter, SimpleSpanProcessor

_tracer = trace.get_tracer("sardar")
_meter = metrics.get_meter("sardar")
_requests_counter = _meter.create_counter("api.requests", description="API requests by route and status")
_latency_hist = _meter.create_histogram("api.latency_ms", unit="ms", description="API handler time")
_jobs_counter = _meter.create_counter("worker.jobs", description="Outbox jobs by topic and result")

RETENTION = timedelta(hours=2)
FLUSH_SECONDS = 2.0

_state = {"process": "unset", "dropped": 0}


@contextmanager
def span(name: str, **attrs) -> Iterator[trace.Span]:
    with _tracer.start_as_current_span(name) as s:
        for key, value in attrs.items():
            if value is not None:
                s.set_attribute(key, value if isinstance(value, str | int | float | bool) else str(value))
        yield s


# ---------------------------------------------------------------- batching writer

class _Buffer:
    """Collects rows in memory and writes them to the store every FLUSH_SECONDS from one daemon thread."""

    def __init__(self, write) -> None:
        self._write = write
        self._rows: list[tuple] = []
        self._lock = threading.Lock()

    def add(self, row: tuple) -> None:
        with self._lock:
            if len(self._rows) < 10_000:  # bounded: a stuck store cannot eat the process memory
                self._rows.append(row)
            else:
                _state["dropped"] += 1

    def flush(self) -> None:
        with self._lock:
            rows, self._rows = self._rows, []
        if not rows:
            return
        try:
            self._write(rows)
        except Exception:  # store locked or read-only: drop, never fail the caller
            _state["dropped"] += len(rows)


_requests: _Buffer | None = None
_spans: _Buffer | None = None
_flusher: threading.Thread | None = None
_stop = threading.Event()


def _store():
    from sardar.app.deps import store

    return store()


def _flush_loop() -> None:
    last_prune = 0.0
    while not _stop.wait(FLUSH_SECONDS):
        flush()
        if time.monotonic() - last_prune > 300:
            try:
                _store().prune_telemetry(datetime.now(UTC) - RETENTION)
            except Exception:
                pass
            last_prune = time.monotonic()


def flush() -> None:
    for buf in (_requests, _spans):
        if buf is not None:
            buf.flush()


_SKIP_SPANS = ("fastapi.", "http GET /api/platform", "http GET /api/ready", "http GET /api/health")


class _StoreSpanProcessor(SpanProcessor):
    def on_end(self, s: ReadableSpan) -> None:
        scope = getattr(s, "instrumentation_scope", None)
        if _spans is None or s.name.startswith(_SKIP_SPANS) or (scope is not None and scope.name.startswith("fastapi")):
            return  # framework spans duplicate our http span; the dashboard's own 2 s polling is noise
        ctx = s.get_span_context()
        start, end = s.start_time or 0, s.end_time or 0
        _spans.add((
            datetime.fromtimestamp(end / 1e9, UTC).isoformat(),
            format(ctx.trace_id, "032x"), format(ctx.span_id, "016x"),
            format(s.parent.span_id, "016x") if s.parent else None,
            s.name, round((end - start) / 1e6, 2),
            s.status.status_code.name.lower(), _state["process"],
            json.dumps({k: v for k, v in (s.attributes or {}).items()}, default=str),
        ))


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        ctx = trace.get_current_span().get_span_context()
        doc = {"ts": datetime.fromtimestamp(record.created, UTC).isoformat(), "level": record.levelname.lower(),
               "process": _state["process"], "logger": record.name, "msg": record.getMessage()}
        if ctx.is_valid:
            doc["trace_id"], doc["span_id"] = format(ctx.trace_id, "032x"), format(ctx.span_id, "016x")
        if record.exc_info:
            doc["exc"] = self.formatException(record.exc_info)
        return json.dumps(doc)


log = logging.getLogger("sardar")


def setup(process: str) -> None:
    """Install the tracer provider, the span/request writers and JSON logging. Idempotent per process."""
    global _requests, _spans, _flusher
    _state["process"] = process
    if _flusher is not None:
        return
    _requests = _Buffer(lambda rows: _store().record_requests(rows))
    _spans = _Buffer(lambda rows: _store().record_spans(rows))

    provider = TracerProvider(resource=Resource.create({"service.name": "sardar-ops-ai",
                                                        "service.instance.id": process}))
    provider.add_span_processor(_StoreSpanProcessor())
    if os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        try:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

            provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        except ImportError:
            log.warning("OTEL_EXPORTER_OTLP_ENDPOINT set but opentelemetry-exporter-otlp is not installed")
    if os.environ.get("SARDAR_OTEL_CONSOLE") == "1":
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    trace.set_tracer_provider(provider)

    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(_JsonFormatter())
    log.handlers[:] = [handler]
    log.setLevel(logging.INFO)
    log.propagate = False

    _stop.clear()
    _flusher = threading.Thread(target=_flush_loop, name="telemetry-flush", daemon=True)
    _flusher.start()


def record_request(method: str, route: str, status: int, ms: float, instance: str) -> None:
    _requests_counter.add(1, {"route": route, "method": method, "status": status})
    _latency_hist.record(ms, {"route": route, "method": method})
    if _requests is not None:
        _requests.add((datetime.now(UTC).isoformat(), instance, method, route, status, round(ms, 2)))


def record_job(topic: str, result: str) -> None:
    _jobs_counter.add(1, {"topic": topic, "result": result})


def dropped() -> int:
    return _state["dropped"]
