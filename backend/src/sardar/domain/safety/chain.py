"""The safety gate: guards in config order (Chain of Responsibility).

Rules: stop at the first `refuse`; collect every `require_approval`; a matching human
approval (the `approval` guard) clears the holds but never a refusal. `gate()` is the
one function Omi's agent and the actions endpoint call to ask "may this run now?".
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from sardar.domain.remediation.model import ALLOW, REFUSE, REQUIRE_APPROVAL, Action, GateDecision
from sardar.domain.safety.config import SafetyConfig
from sardar.domain.safety.context import SafetyContext
from sardar.domain.safety.guards import (
    APPROVAL_MISSING,
    GUARDS,
    RECENT_HUMAN_CHANGE,
    Guard,
)


class UnknownGuardError(ValueError):
    pass


@dataclass(frozen=True)
class GateResult:
    verdict: str                          # allow | refuse | require_approval
    decisions: tuple[GateDecision, ...]   # in chain order, up to and including a refusal

    @property
    def refused_by(self) -> GateDecision | None:
        return next((d for d in self.decisions if d.verdict == REFUSE), None)

    @property
    def holds(self) -> list[GateDecision]:
        return [d for d in self.decisions if d.verdict == REQUIRE_APPROVAL and d.guard != "approval"]

    @property
    def approved(self) -> bool:
        return any(d.guard == "approval" and d.detail.get("approved") for d in self.decisions)

    @property
    def requires_approval(self) -> bool:
        """Some guard asked for a human, whether or not one has already approved."""
        return bool(self.holds) or any(d.guard == "approval" and d.detail.get("holds") for d in self.decisions)

    @property
    def error_code(self) -> str | None:
        """CONTRACTS §7 code for a 409, or None when the action may run."""
        if self.verdict == ALLOW:
            return None
        if self.verdict == REFUSE:
            return self.refused_by.detail.get("error") if self.refused_by else None
        if any(d.detail.get("error") == RECENT_HUMAN_CHANGE for d in self.holds):
            return RECENT_HUMAN_CHANGE
        return APPROVAL_MISSING

    @property
    def message(self) -> str:
        if self.verdict == ALLOW:
            return "allowed: " + "; ".join(d.reason for d in self.decisions if d.guard == "approval" and d.detail.get("approved")) \
                if self.approved else "allowed by every guard"
        if self.verdict == REFUSE and self.refused_by:
            return f"refused by {self.refused_by.guard}: {self.refused_by.reason}"
        return "approval not granted; " + "; ".join(d.reason for d in self.holds or self.decisions[-1:])

    def as_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict, "error": self.error_code, "message": self.message,
            "decisions": [{"guard": d.guard, "verdict": d.verdict, "reason": d.reason, "detail": d.detail}
                          for d in self.decisions],
        }


class SafetyChain:
    def __init__(self, guards: list[Guard]) -> None:
        self.guards = list(guards)

    @classmethod
    def from_config(cls, config: SafetyConfig, extra: dict[str, Any] | None = None) -> SafetyChain:
        """`extra` lets a caller register a new guard class by name without editing this module."""
        registry = {**GUARDS, **(extra or {})}
        unknown = [g for g in config.guards if g not in registry]
        if unknown:
            raise UnknownGuardError(f"safety.yaml names unknown guards: {unknown}")
        return cls([registry[name](config) for name in config.guards])

    @property
    def names(self) -> list[str]:
        return [g.name for g in self.guards]

    def evaluate(self, action: Action, ctx: SafetyContext) -> GateResult:
        decisions: list[GateDecision] = []
        for guard in self.guards:
            decision = guard.check(action, replace(ctx, prior=tuple(decisions)))
            decisions.append(decision)
            if decision.verdict == REFUSE:
                return GateResult(REFUSE, tuple(decisions))
        pending = any(d.verdict == REQUIRE_APPROVAL for d in decisions)
        approved = any(d.guard == "approval" and d.detail.get("approved") for d in decisions)
        return GateResult(REQUIRE_APPROVAL if pending and not approved else ALLOW, tuple(decisions))


def gate(action: Action, ctx: SafetyContext, config: SafetyConfig, chain: SafetyChain | None = None) -> GateResult:
    """Evaluate one action and write the decisions onto it (`gate`, `requires_approval`, `approval_state`)."""
    result = (chain or SafetyChain.from_config(config)).evaluate(action, ctx)
    action.gate = list(result.decisions)
    action.requires_approval = result.requires_approval
    if result.approved:
        action.approval_state = "approved"
    elif result.requires_approval and action.approval_state in ("not_required", "pending"):
        action.approval_state = "pending"
    return result
