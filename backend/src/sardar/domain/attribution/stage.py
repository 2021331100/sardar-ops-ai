"""Attribute stage (owner: Omi): read evidence through the ports, attribute, record the result.

Ports come in through the constructor. State changes go only through the
``IncidentCommand`` driving port, so the stage never writes incident state itself.
"""

from __future__ import annotations

from datetime import timedelta

from sardar.domain.attribution.classify import expected_metrics
from sardar.domain.attribution.enrich import enrich
from sardar.domain.attribution.rank import ATTRIBUTED
from sardar.domain.attribution.service import REQUEST_COUNTER, AttributionInputs, attribute
from sardar.domain.codec import to_jsonable
from sardar.domain.events import EventType
from sardar.domain.ports import (
    ChangeEventSource,
    IncidentCommand,
    LogQuery,
    MetricsQuery,
    Reasoning,
    TraceQuery,
)
from sardar.domain.types import MetricSample, PipelineContext, StageResult, Status

ACTOR = "sardar-attribution"
ROLE = "agent"


class AttributeStage:
    name = "attribute"

    def __init__(
        self,
        logs: LogQuery,
        traces: TraceQuery,
        changes: ChangeEventSource,
        command: IncidentCommand | None = None,
        metrics: MetricsQuery | None = None,
        config: dict | None = None,
        reasoning: Reasoning | None = None,
    ) -> None:
        self.logs = logs
        self.traces = traces
        self.changes = changes
        self.command = command
        self.metrics = metrics
        self.config = config or {}
        self.reasoning = reasoning

    def _metric_names(self) -> list[str]:
        names = {REQUEST_COUNTER}
        for mode in ("pool_overflow", "host_ejection", "retry_exhausted", "rate_limited"):
            names.update(expected_metrics(mode))
        return sorted(names)

    def run(self, ctx: PipelineContext) -> StageResult:
        run = ctx.run
        start, end = run.window_start, run.window_end
        # changes that took effect before the window can still be the cause
        lookback = start - timedelta(days=int(self.config.get("change_lookback_days", 7)))

        samples: list[MetricSample] = []
        if self.metrics is not None:
            for name in self._metric_names():
                samples.extend(self.metrics.series(run.id, name, {}, start, end))

        inputs = AttributionInputs(
            spans=self.traces.search(run.id, start, end),
            logs=self.logs.search(run.id, start, end),
            changes=self.changes.list_changes(run.id, lookback, end),
            metrics=samples,
            window_end=end,
            sources_searched=self.changes.searched_sources(),
            queries={
                "log": self.logs.describe_query(run_id=run.id),
                "span": self.traces.describe_query(run_id=run.id),
                "change": f"changes run_id={run.id} from {lookback.isoformat()} to {end.isoformat()}",
            },
        )
        outcome = attribute(inputs, failure_window_points=int(self.config.get("failure_window_points", 60)))
        att = outcome.attribution
        guardrail_events: list[dict] = []
        if self.reasoning is not None:
            served = {r.id for r in [*inputs.spans, *inputs.logs, *inputs.changes, *inputs.metrics]}
            cause_change = next(
                (c for c in inputs.changes if att.cause and c.id == att.cause.change_event_id), None
            )
            att, guardrail_events = enrich(att, self.reasoning, served.__contains__, cause_change)
        ctx.attribution = att

        incident = ctx.incident
        if incident is not None and self.command is not None:
            if incident.status in (Status.DETECTED, Status.RESOLVED, Status.NEEDS_REVIEW):
                self.command.transition(incident.id, Status.ATTRIBUTING, "attribution started", ACTOR, ROLE)
            for payload in guardrail_events:
                self.command.record(incident.id, EventType.GUARDRAIL_TRIGGERED, ACTOR, ROLE, payload)
            for ref, patterns in outcome.injection:
                self.command.record(
                    incident.id,
                    EventType.INJECTION_FLAGGED,
                    ACTOR,
                    ROLE,
                    {"evidence": to_jsonable(ref), "matched": patterns},
                )
            event = EventType.CAUSE_ATTRIBUTED if att.verdict == ATTRIBUTED else EventType.CAUSE_DECLINED
            self.command.record(
                incident.id,
                event,
                ACTOR,
                ROLE,
                {"attribution": to_jsonable(att), "missing_evidence": att.missing_evidence},
            )
            to = Status.ATTRIBUTED if att.verdict == ATTRIBUTED else Status.NEEDS_REVIEW
            self.command.transition(incident.id, to, att.narrative, ACTOR, ROLE)

        if att.verdict == ATTRIBUTED:
            return StageResult(proceed=True, reason=att.narrative, events=[])
        return StageResult(proceed=False, reason=f"{att.verdict}: operator review needed", events=[])
