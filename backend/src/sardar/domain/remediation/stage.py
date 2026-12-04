"""Decide and Remediate pipeline stages (CONTRACTS §4 Stage). Owner: Ebratul.

The stages write through RemediationService, which writes through IncidentCommand, so they return
no events of their own (the pipeline would otherwise append them twice). They stop the chain with a
reason whenever a human has to act: approval, escalation, nothing to do.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sardar.domain.types import PipelineContext, StageResult, Status

NOT_WIRED = "remediation service not wired (import sardar.adapters.remediation.jobs first)"

# Set by sardar.adapters.remediation.jobs when it is imported (the worker and the API both import it).
# The domain cannot import adapters, so the adapter registers how to build the services instead.
_wiring: Callable[[Any], Any] | None = None


def register_wiring(fn: Callable[[Any], Any]) -> None:
    global _wiring
    _wiring = fn


def wired(services: Any) -> Any:
    """factory.Services (remediation, verify, runs) for Sagor's Services bundle, or None."""
    return _wiring(services) if _wiring is not None else None


def _sync(service: Any, ctx: PipelineContext) -> None:
    """The service moved the incident itself: give the runner the fresh status (it checks it next)."""
    if ctx.incident is not None:
        ctx.incident = service.command.get(ctx.incident.id)


class DecideStage:
    name = "decide"

    def __init__(self, service: Any = None, runs: Any = None) -> None:
        self.service = service
        self.runs = runs

    @classmethod
    def from_services(cls, services: Any) -> DecideStage:
        w = wired(services)
        return cls(w.remediation, w.runs) if w is not None else cls()

    def run(self, ctx: PipelineContext) -> StageResult:
        if self.service is None:
            return StageResult(proceed=False, reason=NOT_WIRED, events=[])
        if ctx.incident is None:
            return StageResult(proceed=False, reason="no incident to plan for", events=[])
        incident = self.service.command.get(ctx.incident.id)
        if incident.status not in (Status.ATTRIBUTED, Status.PLANNING):
            return StageResult(proceed=False, reason=f"incident is {incident.status.value}; nothing to plan",
                               events=[])
        if self.runs is not None:
            self.runs.register(ctx.run)
        out = self.service.propose(incident.id, impact=ctx.impact)
        stored = self.service.get_plan(out["plan"]["id"])
        ctx.plan = stored.plan
        _sync(self.service, ctx)
        if out["next"] == "executing":
            return StageResult(proceed=True, reason="primary step allowed by every guard", events=[])
        return StageResult(proceed=False, reason=f"{out['next']}: {out.get('reason', '')}", events=[])


class RemediateStage:
    name = "remediate"

    def __init__(self, service: Any = None) -> None:
        self.service = service

    @classmethod
    def from_services(cls, services: Any) -> RemediateStage:
        w = wired(services)
        return cls(w.remediation) if w is not None else cls()

    def run(self, ctx: PipelineContext) -> StageResult:
        if self.service is None:
            return StageResult(proceed=False, reason=NOT_WIRED, events=[])
        if ctx.incident is None or ctx.plan is None:
            return StageResult(proceed=False, reason="no plan to execute", events=[])
        stored = self.service.get_plan(ctx.plan.id)
        if stored.primary_action_id is None:
            return StageResult(proceed=False, reason="plan has no executable step", events=[])
        # Same key as the outbox job, so the stage and the worker can both fire without a double effect.
        out = self.service.handle_execute_job({
            "incident_id": ctx.incident.id, "plan_id": stored.plan.id, "action_id": stored.primary_action_id,
            "idempotency_key": f"auto-{stored.plan.id}-{stored.primary_action_id}",
        })
        _sync(self.service, ctx)
        if out.get("outcome") in ("applied", "replayed"):
            return StageResult(proceed=True, reason=f"{out['outcome']}: verifying", events=[])
        return StageResult(proceed=False, reason=f"{out.get('outcome')}: {out.get('message', '')}", events=[])
