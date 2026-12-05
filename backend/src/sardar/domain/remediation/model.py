"""Decide/Remediate vocabulary on top of Sagor's shared types (CONTRACTS.md §3).

The dataclasses and enums are `sardar.domain.types`; this module only adds the verdict
constants and small helpers the safety chain and ladder share.
"""
from __future__ import annotations

from typing import Any

from sardar.domain.types import Action, Autonomy, GateDecision, IdempotencyClass, LadderLevel, Plan

ALLOW = "allow"
REFUSE = "refuse"
REQUIRE_APPROVAL = "require_approval"

# Kinds that only hand the incident to a human. They never change the mesh, so the
# kill switch, autonomy and rate limit do not hold them back.
HUMAN_HANDOFF_KINDS = frozenset({"escalate", "ask_operator"})

# Idempotency keys of the undo writes a stop makes ("undo-" + the apply's key): the cluster history tells an
# apply from its undo by this prefix.
UNDO_PREFIX = "undo-"


def rank(level: Autonomy) -> int:
    """L0 -> 0 ... L3 -> 3."""
    return int(Autonomy(level).value[1])


def parse_autonomy(value: Any) -> Autonomy:
    if isinstance(value, Autonomy):
        return value
    try:
        return Autonomy(str(value).strip().upper())
    except ValueError as exc:
        raise ValueError(f"unknown autonomy level {value!r} (use L0-L3)") from exc


def decision(guard: str, verdict: str, reason: str, detail: dict | None = None) -> GateDecision:
    return GateDecision(guard=guard, verdict=verdict, reason=reason, detail=dict(detail or {}))


__all__ = [
    "ALLOW", "HUMAN_HANDOFF_KINDS", "REFUSE", "REQUIRE_APPROVAL", "Action", "Autonomy", "GateDecision",
    "IdempotencyClass", "LadderLevel", "Plan", "decision", "parse_autonomy", "rank",
]
