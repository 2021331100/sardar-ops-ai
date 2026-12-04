"""Anti-Corruption Layer helpers shared by the log and trace adapters.

Translates vendor shapes (OTLP/JSON attribute lists, old and new semantic
convention names, numeric enums, offset-aware timestamps) into the plain field
names CONTRACTS.md uses. Nothing outside this boundary sees raw OTLP.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

# old / vendor attribute name -> name used inside the platform
ATTRIBUTE_ALIASES = {
    "http.status_code": "http.response.status_code",
    "http.method": "http.request.method",
    "http.url": "url.full",
    "net.peer.name": "server.address",
    "Service_Name": "service.name",
    "service_name": "service.name",
    "x-request-id": "request_id",
    "x_request_id": "request_id",
    "guid:x-request-id": "request_id",
}

SPAN_KIND = {0: "UNSPECIFIED", 1: "INTERNAL", 2: "SERVER", 3: "CLIENT", 4: "PRODUCER", 5: "CONSUMER"}
STATUS_CODE = {0: "UNSET", 1: "OK", 2: "ERROR"}


def any_value(value: dict | None) -> Any:
    """Decode an OTLP AnyValue."""
    if not isinstance(value, dict):
        return value
    if "stringValue" in value:
        return value["stringValue"]
    if "intValue" in value:
        return int(value["intValue"])
    if "doubleValue" in value:
        return float(value["doubleValue"])
    if "boolValue" in value:
        return bool(value["boolValue"])
    if "arrayValue" in value:
        return [any_value(v) for v in value["arrayValue"].get("values", [])]
    if "kvlistValue" in value:
        return attributes(value["kvlistValue"].get("values", []))
    return None


def normalise_attributes(attrs: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, val in attrs.items():
        name = ATTRIBUTE_ALIASES.get(key, key)
        if name == "http.response.status_code" and val is not None:
            try:
                val = int(val)
            except (TypeError, ValueError):
                pass
        # the newer name wins if both are present
        if name in out and key != name:
            continue
        out[name] = val
    return out


def attributes(items: list[dict] | None) -> dict[str, Any]:
    """OTLP ``[{key, value:{...}}]`` -> normalised ``{key: value}``."""
    raw = {item["key"]: any_value(item.get("value")) for item in items or [] if "key" in item}
    return normalise_attributes(raw)


def parse_ts(value: str | None) -> datetime | None:
    """ISO-8601 with offset -> aware UTC datetime. A naive timestamp is rejected (None)."""
    if not value:
        return None
    try:
        ts = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    if ts.tzinfo is None:
        return None
    return ts.astimezone(UTC)


def from_unix_nano(value: str | int | None) -> datetime | None:
    if value in (None, "", 0, "0"):
        return None
    return datetime.fromtimestamp(int(value) / 1e9, tz=UTC)


def content_id(prefix: str, record: dict) -> str:
    """Stable id derived from content, for records that arrive without one."""
    blob = json.dumps(record, sort_keys=True, separators=(",", ":"), default=str)
    return f"{prefix}-{hashlib.sha256(blob.encode('utf-8')).hexdigest()[:10]}"
