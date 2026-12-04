"""Pipes and Filters: the eight-stage chain (statement §18-19). Owner: Sagor. Standard library only.

Collect -> Observe -> Correlate -> Attribute -> Decide -> Remediate -> Verify -> Learn.

Contract for stage owners (CONTRACTS.md §4 Stage):
- A stage reads and fills the PipelineContext (ctx.anomaly, ctx.sli, ctx.attribution, ctx.plan ...).
- A stage RETURNS its domain events in StageResult.events; the runner persists them on the incident with
  IncidentCommand.record(). Stages do not write incident events themselves. `id`, `seq`, `ts` and
  `entity_id` of a returned event are ignored (the command service assigns them); `type`, `actor`, `role`
  and `payload` are kept. Use `stage_event()` to build one.
- `proceed=False` ends the chain; the runner records the stage and reason in the outcome.
- Remediate and Verify own their status changes (they receive IncidentCommand in their constructor).

Status changes the runner makes (sagor.md step 3, agreed with Omi and Ebratul):
- after Observe: ctx.anomaly set -> IncidentCommand.open() (dedup by signature); no anomaly -> stop,
  no incident ("no user-visible burn" is Observe's reason).
- before Correlate: DETECTED or NEEDS_REVIEW -> ATTRIBUTING.
- after Attribute: verdict "attributed" -> ATTRIBUTED; anything else (declined, needs_choice, no
  attribution produced) -> NEEDS_REVIEW and the chain stops, waiting for a reviewer.
- after Decide: ATTRIBUTED -> PLANNING.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sardar.domain.events import DomainEvent
from sardar.domain.ports import IncidentCommand, Stage
from sardar.domain.types import PipelineContext, Status

STAGE_ORDER: tuple[str, ...] = (
    "collect", "observe", "correlate", "attribute", "decide", "remediate", "verify", "learn",
)

SpanFactory = Callable[..., AbstractContextManager]

PIPELINE_ACTOR = "auto-agent"
PIPELINE_ROLE = "agent"


def _no_span(name: str, **attrs) -> AbstractContextManager:
    return nullcontext()


def stage_event(type_: str, payload: dict, *, actor: str = PIPELINE_ACTOR, role: str = PIPELINE_ROLE) -> DomainEvent:
    """Build an event for StageResult.events. The runner assigns id, seq, ts and the incident."""
    return DomainEvent(
        id="", seq=None, entity_id="", entity_type="incident", type=type_, actor=actor, role=role,
        ts=datetime.fromtimestamp(0, UTC), payload=payload, correlation_id=None,
    )


@dataclass
class PipelineOutcome:
    run_id: str
    incident_id: str | None = None
    completed: list[str] = field(default_factory=list)
    stopped_at: str | None = None
    reason: str = ""
    events: list[DomainEvent] = field(default_factory=list)

    @property
    def finished(self) -> bool:
        return self.stopped_at is None


class Pipeline:
    """Runs stages in order and applies the status changes listed in the module docstring."""

    def __init__(self, stages: list[Stage], command: IncidentCommand, span: SpanFactory = _no_span) -> None:
        names = [s.name for s in stages]
        unknown = [n for n in names if n not in STAGE_ORDER]
        if unknown:
            raise ValueError(f"unknown pipeline stage(s): {unknown}; known: {list(STAGE_ORDER)}")
        if names != sorted(names, key=STAGE_ORDER.index):
            raise ValueError(f"stages out of order: {names}; required order: {list(STAGE_ORDER)}")
        self.stages = stages
        self.command = command
        self._span = span

    def __iter__(self) -> Iterator[Stage]:
        return iter(self.stages)

    # ------------------------------------------------------------ helpers
    def _refresh(self, ctx: PipelineContext) -> None:
        if ctx.incident is not None:
            ctx.incident = self.command.get(ctx.incident.id)

    def _move(self, ctx: PipelineContext, to: Status, reason: str) -> None:
        assert ctx.incident is not None
        ctx.incident = self.command.transition(ctx.incident.id, to, reason, PIPELINE_ACTOR, PIPELINE_ROLE)

    def _persist(self, ctx: PipelineContext, events: list[DomainEvent]) -> None:
        assert ctx.incident is not None
        for e in events:
            self.command.record(ctx.incident.id, e.type, e.actor or PIPELINE_ACTOR, e.role or PIPELINE_ROLE, e.payload)
        if events:
            self._refresh(ctx)

    # ------------------------------------------------------------ run
    def run(self, ctx: PipelineContext, start_at: str | None = None) -> PipelineOutcome:
        """Run from the first stage, or from `start_at` (resume after review / reopen)."""
        if start_at is not None and start_at not in [s.name for s in self.stages]:
            raise ValueError(f"cannot start at {start_at!r}: not a configured stage")
        outcome = PipelineOutcome(run_id=ctx.run.id, incident_id=ctx.incident.id if ctx.incident else None)
        pending: list[DomainEvent] = []  # events produced before the incident exists (collect/observe)
        started = start_at is None

        for stage in self.stages:
            if not started:
                if stage.name != start_at:
                    continue
                started = True

            if stage.name == "correlate" and ctx.incident is not None:
                if ctx.incident.status in (Status.DETECTED, Status.NEEDS_REVIEW):
                    self._move(ctx, Status.ATTRIBUTING, "correlating evidence")

            with self._span(f"stage.{stage.name}", run_id=ctx.run.id,
                            incident_id=ctx.incident.id if ctx.incident else None):
                result = stage.run(ctx)
            outcome.completed.append(stage.name)
            outcome.events.extend(result.events)

            if ctx.incident is None:
                pending.extend(result.events)
            else:
                self._persist(ctx, result.events)

            if stage.name == "observe" and ctx.incident is None:
                if ctx.anomaly is None:
                    outcome.stopped_at = stage.name
                    outcome.reason = result.reason if not result.proceed else "no anomaly detected"
                    return outcome
                ctx.incident = self.command.open(ctx.anomaly, PIPELINE_ACTOR, PIPELINE_ROLE)
                outcome.incident_id = ctx.incident.id
                self._persist(ctx, pending)
                pending = []

            if stage.name == "attribute" and ctx.incident is not None and ctx.incident.status is Status.ATTRIBUTING:
                verdict = ctx.attribution.verdict if ctx.attribution else None
                if verdict == "attributed":
                    self._move(ctx, Status.ATTRIBUTED, "cause attributed with evidence")
                else:
                    why = {
                        "declined": "evidence does not support a specific cause",
                        "needs_choice": "a human must choose between candidate causes",
                        None: "no attribution produced",
                    }.get(verdict, f"attribution verdict {verdict!r}")
                    self._move(ctx, Status.NEEDS_REVIEW, why)
                    outcome.stopped_at = stage.name
                    outcome.reason = f"needs review: {why}"
                    return outcome

            if stage.name == "decide" and ctx.incident is not None and ctx.incident.status is Status.ATTRIBUTED:
                self._move(ctx, Status.PLANNING, "recovery plan proposed")

            if not result.proceed:
                outcome.stopped_at = stage.name
                outcome.reason = result.reason
                return outcome

        return outcome
