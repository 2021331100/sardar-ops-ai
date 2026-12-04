"""Verify pipeline stage (CONTRACTS §4 Stage). Owner: Ebratul."""
from __future__ import annotations

from typing import Any

from sardar.domain.types import PipelineContext, StageResult, Status, Verification


class VerifyStage:
    name = "verify"

    def __init__(self, service: Any = None) -> None:
        self.service = service              # VerifyService

    def run(self, ctx: PipelineContext) -> StageResult:
        if self.service is None:
            return StageResult(proceed=False, reason="verify service not wired", events=[])
        if ctx.incident is None:
            return StageResult(proceed=False, reason="no incident to verify", events=[])
        incident = self.service.r.command.get(ctx.incident.id)
        if incident.status is not Status.VERIFYING:
            return StageResult(proceed=False, reason=f"incident is {incident.status.value}; nothing to verify",
                               events=[])
        out = self.service.verify(incident.id)
        v = out["verification"]
        ctx.verification = Verification(**{**v, "recorded_at": self.service.r.clock.now()})
        if out["next"] == "close":
            return StageResult(proceed=True, reason="recovery verified; a human closes the incident", events=[])
        return StageResult(proceed=False, reason=f"{out['next']}: {v['note']}", events=[])
