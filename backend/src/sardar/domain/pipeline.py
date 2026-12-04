"""Pipes and Filters: the eight-stage chain (statement §18-19). Owner: Sagor. Standard library only.

Collect -> Observe -> Correlate -> Attribute -> Decide -> Remediate -> Verify -> Learn.
Any stage can end the chain with proceed=False and a reason; the runner records why it stopped.
The stage list comes from configuration (app/deps.py builds it), never hard-coded here.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field

from sardar.domain.events import DomainEvent
from sardar.domain.ports import Stage
from sardar.domain.types import PipelineContext

STAGE_ORDER: tuple[str, ...] = (
    "collect", "observe", "correlate", "attribute", "decide", "remediate", "verify", "learn",
)

SpanFactory = Callable[..., AbstractContextManager]


def _no_span(name: str, **attrs) -> AbstractContextManager:
    return nullcontext()


@dataclass
class PipelineOutcome:
    completed: list[str] = field(default_factory=list)
    stopped_at: str | None = None
    reason: str = ""
    events: list[DomainEvent] = field(default_factory=list)


class Pipeline:
    def __init__(self, stages: list[Stage], span: SpanFactory = _no_span) -> None:
        self.stages = stages
        self._span = span

    def __iter__(self) -> Iterator[Stage]:
        return iter(self.stages)

    def run(self, ctx: PipelineContext, on_events: Callable[[list[DomainEvent]], None] | None = None) -> PipelineOutcome:
        outcome = PipelineOutcome()
        for stage in self.stages:
            with self._span(f"stage.{stage.name}", run_id=ctx.run.id):
                result = stage.run(ctx)
            outcome.events.extend(result.events)
            if on_events and result.events:
                on_events(result.events)
            outcome.completed.append(stage.name)
            if not result.proceed:
                outcome.stopped_at = stage.name
                outcome.reason = result.reason
                break
        return outcome
