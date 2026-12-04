"""Incident lifecycle (statement §9, CONTRACTS.md §6). Owner: Sagor. Standard library only.

The transition table below is the ONLY definition of legal status changes. Nothing else may change an
incident's status: IncidentCommand.transition() calls check_transition() first.
"""

from __future__ import annotations

from sardar.domain.errors import InvalidTransition, VerificationMissing
from sardar.domain.types import Status

S = Status

TRANSITIONS: dict[Status, frozenset[Status]] = {
    S.DETECTED: frozenset({S.ATTRIBUTING}),
    S.ATTRIBUTING: frozenset({S.ATTRIBUTED, S.NEEDS_REVIEW}),
    S.NEEDS_REVIEW: frozenset({S.ATTRIBUTING}),
    S.ATTRIBUTED: frozenset({S.PLANNING}),
    S.PLANNING: frozenset({S.AWAITING_APPROVAL, S.EXECUTING, S.ESCALATED}),
    S.AWAITING_APPROVAL: frozenset({S.EXECUTING, S.NEEDS_REVIEW, S.ESCALATED}),
    S.EXECUTING: frozenset({S.VERIFYING, S.ESCALATED}),
    S.VERIFYING: frozenset({S.RESOLVED, S.PLANNING, S.ESCALATED}),
    S.ESCALATED: frozenset({S.PLANNING}),
    S.RESOLVED: frozenset({S.ATTRIBUTING}),  # reopen; the earlier closure is preserved in history
}


def allowed_targets(current: Status) -> frozenset[Status]:
    return TRANSITIONS.get(current, frozenset())


def check_transition(
    current: Status,
    to: Status,
    *,
    has_verification: bool = False,
    has_closure: bool = False,
) -> None:
    """Raise if `current -> to` is not legal. RESOLVED needs a recorded verification AND a closure record."""
    if to not in allowed_targets(current):
        allowed = ", ".join(sorted(s.value for s in allowed_targets(current))) or "none"
        raise InvalidTransition(
            f"Cannot move incident from {current.value} to {to.value}",
            detail=f"current status is {current.value}; allowed next statuses: {allowed}",
        )
    if to is S.RESOLVED and not (has_verification and has_closure):
        missing = [n for n, ok in (("recovery_verified", has_verification), ("closure", has_closure)) if not ok]
        raise VerificationMissing(
            "A verified recovery and a closure record are required before RESOLVED",
            detail=f"missing: {', '.join(missing)}; incident stays in {current.value}",
        )
