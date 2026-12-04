"""Learn stage (R14, owner: Omi): the last stage of the pipeline.

Learning itself happens elsewhere, from recorded facts:

* operator corrections with a rule are stored by the review API and applied by the
  attribute stage of later incidents (``learning_applied``);
* calibration is measured on demand (``POST /learn/calibration``);
* the post-incident review is rendered from the history (``GET /incidents/{id}/review``).

This stage writes nothing. It states what is still open for learning on this incident,
so the pipeline record ends with the next human step.
"""

from __future__ import annotations

from sardar.domain.types import PipelineContext, StageResult


def learning_note(ctx: PipelineContext) -> str:
    att = ctx.attribution
    if att is None:
        return "no attribution to learn from"
    parts = [f"attribution {att.verdict}, review {att.review_state}"]
    if att.review_state == "unconfirmed":
        parts.append("a human confirmation or correction (optionally with a rule) is pending")
    if ctx.verification is not None:
        v = ctx.verification
        parts.append(
            "recovery verified"
            if v.recovered
            else "recovery not verified: record what did not work in the review"
        )
    if ctx.incident is not None:
        parts.append(f"review at /incidents/{ctx.incident.id}/review")
    return "; ".join(parts)


class LearnStage:
    name = "learn"

    def run(self, ctx: PipelineContext) -> StageResult:
        return StageResult(proceed=True, reason=learning_note(ctx), events=[])
