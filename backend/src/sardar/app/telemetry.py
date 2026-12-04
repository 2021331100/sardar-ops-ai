"""The platform's own telemetry (R13). Owner: Sagor.

Everyone uses `span()` for stages, tool calls and LLM calls:
    from sardar.app.telemetry import span
    with span("tool.query_metrics", incident_id=..., run_id=...):
        ...
H0 version: OpenTelemetry tracer with no exporter configured. OTLP/console export and the platform's
own metrics are added in step 5 (sagor.md).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from opentelemetry import trace

_tracer = trace.get_tracer("sardar")


@contextmanager
def span(name: str, **attrs) -> Iterator[trace.Span]:
    with _tracer.start_as_current_span(name) as s:
        for key, value in attrs.items():
            if value is not None:
                s.set_attribute(key, value if isinstance(value, str | int | float | bool) else str(value))
        yield s
