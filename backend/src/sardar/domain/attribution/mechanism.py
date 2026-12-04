"""Which configuration fields can produce which failure mode.

Attribution is by mechanism, not by recency (R10, scenario J): a change is a
candidate only if the field it touched can cause the observed failure mode, on
the object the failing traffic actually goes through, in the direction that
causes it (a limit that was *lowered* can cause overflow; one that was raised
cannot).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .classify import (
    DEADLINE,
    HOST_EJECTION,
    POOL_OVERFLOW,
    RATE_LIMITED,
    RETRY_EXHAUSTED,
    UPSTREAM_ERROR,
    UPSTREAM_RESET,
)

# mode -> regexes over the dotted field path
_MODE_FIELDS: dict[str, tuple[str, ...]] = {
    POOL_OVERFLOW: (
        r"connectionPool\.tcp\.maxConnections$",
        r"connectionPool\.http\.http1MaxPendingRequests$",
        r"connectionPool\.http\.http2MaxRequests$",
        r"connectionPool\.http\.maxRequestsPerConnection$",
    ),
    HOST_EJECTION: (r"outlierDetection\.",),
    DEADLINE: (r"(^|\.)timeout$", r"perTryTimeout$"),
    RETRY_EXHAUSTED: (r"retries\.", r"retryBudget"),
    RATE_LIMITED: (r"local_?rate_?limit", r"token_?bucket", r"rateLimit"),
    UPSTREAM_RESET: (r"connectionPool\.tcp\.(idleTimeout|tcpKeepalive)", r"maxRequestsPerConnection$"),
    UPSTREAM_ERROR: (),  # the mesh does not cause these; look outside the mesh
}

# A distinguishing metric narrows a mode to the specific limit that bound.
_SIGNAL_FIELDS: dict[str, tuple[str, ...]] = {
    "upstream_rq_pending_overflow": (r"http1MaxPendingRequests$", r"maxConnections$"),
    "upstream_cx_overflow": (r"maxConnections$",),
    "upstream_rq_active_overflow": (r"http2MaxRequests$",),
    "outlier_detection_ejections_active": (r"outlierDetection\.",),
}

# Modes where a *lower* numeric value makes the failure more likely.
_LOWER_IS_WORSE = {POOL_OVERFLOW, RATE_LIMITED, RETRY_EXHAUSTED, DEADLINE}


def field_matches_mode(field: str | None, mode: str) -> bool:
    if not field:
        return False
    return any(re.search(p, field) for p in _MODE_FIELDS.get(mode, ()))


def field_matches_signal(field: str | None, signal: str) -> bool:
    """True if ``field`` is the limit a distinguishing metric points at."""
    if not field:
        return False
    for key, pats in _SIGNAL_FIELDS.items():
        if key in signal:
            return any(re.search(p, field) for p in pats)
    return False


def _number(value: str | None) -> float | None:
    if value is None:
        return None
    match = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*(ms|s|m)?\s*", str(value))
    if not match:
        return None
    num = float(match.group(1))
    unit = match.group(2)
    return num / 1000 if unit == "ms" else num * 60 if unit == "m" else num


@dataclass(frozen=True)
class DirectionCheck:
    supports: bool | None  # None = cannot tell (non-numeric values)
    reason: str


def direction_supports(mode: str, previous: str | None, current: str | None) -> DirectionCheck:
    """Does the change's direction make ``mode`` more likely?"""
    before, after = _number(previous), _number(current)
    if before is None or after is None:
        return DirectionCheck(None, "values are not numeric; direction not assessed")
    if before == after:
        return DirectionCheck(False, f"value unchanged ({previous}); cannot cause a new failure")
    if mode in _LOWER_IS_WORSE:
        if after < before:
            return DirectionCheck(True, f"limit lowered {previous} -> {current}")
        return DirectionCheck(False, f"limit raised {previous} -> {current}; that relieves {mode}, it does not cause it")
    return DirectionCheck(None, "direction not meaningful for this failure mode")


def mesh_can_cause(mode: str) -> bool:
    """False for failures the mesh configuration does not produce (scenario L)."""
    return bool(_MODE_FIELDS.get(mode))
