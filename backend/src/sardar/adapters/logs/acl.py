"""Log ACL: fixture log lines and OTLP/JSON logs -> the ``LogLine`` field shape.

The proxy library writes its message as a JSON string. It is parsed here; if
parsing fails the raw message is kept and ``attrs["parse_error"]`` is set, so the
original input is never lost. The message text stays untrusted data: nothing in
it is interpreted as an instruction (see domain/agent/injection.py).
"""

from __future__ import annotations

import json

from sardar.adapters.traces.otlp import (
    attributes,
    content_id,
    from_unix_nano,
    normalise_attributes,
    parse_ts,
)

_PASSTHROUGH = ("response_flags", "reporter", "request_id", "upstream_cluster")


def _parse_message(message: str) -> tuple[dict, bool]:
    text = (message or "").strip()
    if not text.startswith("{"):
        return {}, False
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return {}, True
    return (parsed, False) if isinstance(parsed, dict) else ({}, True)


def from_fixture_log(rec: dict, run_id: str) -> dict:
    parsed, failed = _parse_message(rec.get("message", ""))
    attrs: dict = {f"msg.{k}": v for k, v in parsed.items()}
    if "msg" in parsed:
        attrs["text"] = parsed["msg"]
    for key in _PASSTHROUGH:
        if rec.get(key) is not None:
            attrs[key] = rec[key]
    if failed:
        attrs["parse_error"] = True
    return {
        "id": rec["id"],
        "run_id": run_id,
        "ts": parse_ts(rec.get("timestamp")),
        "service": rec.get("service"),
        "level": str(rec.get("level") or "").lower(),
        "message": rec.get("message", ""),
        "trace_id": rec.get("trace_id") or None,
        "attrs": normalise_attributes(attrs),
    }


def from_otlp_logs(payload: dict, run_id: str) -> list[dict]:
    lines: list[dict] = []
    for rl in payload.get("resourceLogs", []):
        resource = attributes(rl.get("resource", {}).get("attributes"))
        for sl in rl.get("scopeLogs", []):
            for rec in sl.get("logRecords", []):
                attrs = attributes(rec.get("attributes"))
                body = rec.get("body", {})
                message = body.get("stringValue", "") if isinstance(body, dict) else str(body)
                service = attrs.pop("service.name", None) or resource.get("service.name")
                attrs["text"] = message
                lines.append({
                    "id": content_id("LOG", rec),
                    "run_id": run_id,
                    "ts": from_unix_nano(rec.get("timeUnixNano")),
                    "service": service,
                    "level": str(rec.get("severityText") or "").lower(),
                    "message": message,
                    "trace_id": rec.get("traceId") or None,
                    "attrs": attrs,
                })
    return lines


def normalise_logs(data: dict, run_id: str) -> list[dict]:
    if "log_lines" in data:
        return [from_fixture_log(r, run_id) for r in data["log_lines"]]
    otlp = (data.get("otlp") or {}).get("logs")
    return from_otlp_logs(otlp, run_id) if otlp else []
