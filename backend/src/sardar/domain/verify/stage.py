"""PLACEHOLDER created by Sagor at H0 (CONTRACTS.md §2). Owner: Ebratul - replace freely."""

from __future__ import annotations

from sardar.domain.types import PipelineContext, StageResult


class VerifyStage:
    name = "verify"

    def run(self, ctx: PipelineContext) -> StageResult:
        return StageResult(proceed=True, reason="stub", events=[])
