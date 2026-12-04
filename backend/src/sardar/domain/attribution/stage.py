"""Attribute stage (owner: Omi): read evidence through the ports, attribute, return the events.

Follows the pipeline runner rules (CONTRACTS.md §4): the stage never writes events or
changes status itself. It returns ``cause_attributed`` / ``cause_declined``,
``injection_flagged`` and ``guardrail_triggered`` events, and the runner records them and
moves the incident to ATTRIBUTED or NEEDS_REVIEW from ``ctx.attribution.verdict``.
"""

from __future__ import annotations

import importlib
from datetime import timedelta

from sardar.domain.attribution.classify import expected_metrics
from sardar.domain.attribution.enrich import enrich
from sardar.domain.attribution.rank import ATTRIBUTED
from sardar.domain.attribution.service import REQUEST_COUNTER, AttributionInputs, attribute
from sardar.domain.codec import to_jsonable
from sardar.domain.events import DomainEvent, EventType
from sardar.domain.pipeline import stage_event
from sardar.domain.ports import ChangeEventSource, LogQuery, MetricsQuery, Reasoning, TraceQuery
from sardar.domain.types import MetricSample, PipelineContext, StageResult

ACTOR = "sardar-attribution"
ROLE = "agent"
# composition hook on the adapter side (the domain imports no adapter module directly)
WIRING = "sardar.adapters.reasoning.wiring:attribution_ports"


class AttributeStage:
    name = "attribute"

    def __init__(
        self,
        logs: LogQuery,
        traces: TraceQuery,
        changes: ChangeEventSource,
        metrics: MetricsQuery | None = None,
        config: dict | None = None,
        reasoning: Reasoning | None = None,
    ) -> None:
        self.logs = logs
        self.traces = traces
        self.changes = changes
        self.metrics = metrics
        self.config = config or {}
        self.reasoning = reasoning

    @classmethod
    def from_services(cls, services) -> AttributeStage:
        module, _, attr = WIRING.partition(":")
        ports = getattr(importlib.import_module(module), attr)(services)
        return cls(**ports)

    def _metric_names(self) -> list[str]:
        names = {REQUEST_COUNTER}
        for mode in ("pool_overflow", "host_ejection", "retry_exhausted", "rate_limited"):
            names.update(expected_metrics(mode))
        return sorted(names)

    def _event(self, type_: str, payload: dict) -> DomainEvent:
        return stage_event(type_, payload, actor=ACTOR, role=ROLE)

    def run(self, ctx: PipelineContext) -> StageResult:
        run = ctx.run
        start, end = run.window_start, run.window_end
        # changes that took effect before the window can still be the cause
        lookback = start - timedelta(days=int(self.config.get("change_lookback_days", 7)))

        samples: list[MetricSample] = []
        if self.metrics is not None:
            for name in self._metric_names():
                samples.extend(self.metrics.series(run.id, name, {}, start, end))

        changes = self.changes.list_changes(run.id, lookback, end)
        inputs = AttributionInputs(
            spans=self.traces.search(run.id, start, end),
            logs=self.logs.search(run.id, start, end),
            changes=changes,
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
            cause_change = next((c for c in changes if att.cause and c.id == att.cause.change_event_id), None)
            att, guardrail_events = enrich(att, self.reasoning, served.__contains__, cause_change)
        ctx.attribution = att

        events = [self._event(EventType.GUARDRAIL_TRIGGERED, p) for p in guardrail_events]
        events += [
            self._event(EventType.INJECTION_FLAGGED, {"evidence": to_jsonable(ref), "matched": patterns})
            for ref, patterns in outcome.injection
        ]
        verdict_event = EventType.CAUSE_ATTRIBUTED if att.verdict == ATTRIBUTED else EventType.CAUSE_DECLINED
        events.append(
            self._event(
                verdict_event, {"attribution": to_jsonable(att), "missing_evidence": att.missing_evidence}
            )
        )
        if att.verdict == ATTRIBUTED:
            return StageResult(proceed=True, reason=att.narrative, events=events)
        return StageResult(proceed=False, reason=f"{att.verdict}: operator review needed", events=events)
