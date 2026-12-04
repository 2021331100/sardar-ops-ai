"""Trajectory steps (owner: Omi): one record per stage or agent step, digested for review.

Digests are the first 12 hex characters of a SHA-256 over canonical JSON, so a reviewer
can tell whether two steps saw the same input without the record holding all of it.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime

from ..types import GateDecision, TrajectoryStep


def digest(value: object) -> str:
    blob = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


def step(
    *,
    incident_id: str,
    number: int,
    stage: str,
    inputs: object,
    summary: str,
    result: object,
    at: datetime,
    tool: str | None = None,
    args: dict | None = None,
    guardrails: list[GateDecision] | None = None,
    duration_ms: int = 0,
    tokens_in: int = 0,
    tokens_out: int = 0,
) -> TrajectoryStep:
    return TrajectoryStep(
        incident_id=incident_id,
        step=number,
        stage=stage,
        input_digest=digest(inputs),
        reasoning_summary=summary,
        tool=tool,
        args=dict(args or {}),
        result_digest=digest(result),
        guardrails=list(guardrails or []),
        duration_ms=duration_ms,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        at=at,
    )
