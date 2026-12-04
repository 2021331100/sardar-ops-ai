"""Attribute stage (owner: Omi): read evidence through the ports, attribute, return the events.

Follows the pipeline runner rules (CONTRACTS.md §4): the stage never writes events or
changes status itself. It returns ``cause_attributed`` / ``cause_declined``,
``injection_flagged`` and ``guardrail_triggered`` events, and the runner records them and
moves the incident to ATTRIBUTED or NEEDS_REVIEW from ``ctx.attribution.verdict``.
"""

from __future__ import annotations

import dataclasses
import importlib
from datetime import timedelta
from typing import Callable  # noqa: UP035  (CONTRACTS §1 allow-list has typing, not collections.abc)

from sardar.domain.agent.guardrails import AgentBudget
from sardar.domain.agent.loop import run_agent
from sardar.domain.agent.tools import build_read_tools
from sardar.domain.attribution.classify import expected_metrics
from sardar.domain.attribution.enrich import _produced_by, enrich
from sardar.domain.attribution.model_reading import check_owner, read_logs
from sardar.domain.attribution.rank import ATTRIBUTED
from sardar.domain.attribution.scope import Scope, scope_from
from sardar.domain.attribution.service import REQUEST_COUNTER, AttributionInputs, attribute
from sardar.domain.codec import to_jsonable
from sardar.domain.events import DomainEvent, EventType
from sardar.domain.learn.rules import Applied, LearnedRule, apply_learning
from sardar.domain.pipeline import stage_event
from sardar.domain.ports import ChangeEventSource, Clock, LogQuery, MetricsQuery, Reasoning, TraceQuery
from sardar.domain.types import MetricSample, PipelineContext, StageResult

ACTOR = "sardar-attribution"
ROLE = "agent"
# composition hook on the adapter side (the domain imports no adapter module directly)
WIRING = "sardar.adapters.reasoning.wiring:attribution_ports"


def _scope(ctx: PipelineContext) -> Scope:
    """What fired: the anomaly when the pipeline has it, else the incident's signature (a retry)."""
    a, inc = ctx.anomaly, ctx.incident
    return scope_from(
        a.kind if a is not None else None,
        a.detail if a is not None else None,
        getattr(inc, "signature", None) or getattr(a, "signature", None),
        getattr(a, "service", None) or getattr(inc, "service", None),
    )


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
        clock: Clock | None = None,
        budget: dict | None = None,
        allowed_tools: list[str] | None = None,
        stop_reason: Callable[[str], str | None] | None = None,
        autonomy: Callable[[str], str] | None = None,
        learned_rules: Callable[[], list[LearnedRule]] | None = None,
        allowed_actions: list[str] | None = None,
        prior_proposals: Callable[[str], list[str]] | None = None,
        learned_rule_problems: Callable[[], list[str]] | None = None,
    ) -> None:
        self.logs = logs
        self.traces = traces
        self.changes = changes
        self.metrics = metrics
        self.config = config or {}
        self.reasoning = reasoning
        self.clock = clock
        self.budget = budget
        self.allowed_tools = allowed_tools
        self.stop_reason = stop_reason or (lambda _incident_id: None)
        self.autonomy = autonomy
        self.learned_rules = learned_rules
        self.allowed_actions = allowed_actions
        self.prior_proposals = prior_proposals or (lambda _incident_id: [])
        self.learned_rule_problems = learned_rule_problems or (lambda: [])

    @classmethod
    def from_services(cls, services) -> AttributeStage:
        module, _, attr = WIRING.partition(":")
        ports = getattr(importlib.import_module(module), attr)(services)
        return cls(**ports)

    def _metric_names(self, scope: Scope | None = None) -> list[str]:
        names = {REQUEST_COUNTER}
        for mode in ("pool_overflow", "host_ejection", "retry_exhausted", "rate_limited"):
            names.update(expected_metrics(mode))
        indicator = self._indicator(scope)
        if indicator and indicator.get("metric"):
            names.add(str(indicator["metric"]))
        return sorted(names)

    def _indicator(self, scope: Scope | None) -> dict | None:
        """The indicator that fired, by its id, or by its kind on a retry that has only the signature."""
        table = self.config.get("indicators") or {}
        if scope is None or not table:
            return None
        sli_id = scope.detail.get("sli_id")
        if sli_id in table:
            return table[sli_id]
        return table.get(str(scope.kind)) or next(
            (v for v in table.values() if v.get("kind") == scope.kind), None)

    def _event(self, type_: str, payload: dict) -> DomainEvent:
        return stage_event(type_, payload, actor=ACTOR, role=ROLE)

    def _agent_enabled(self) -> bool:
        return (
            self.reasoning is not None
            and self.clock is not None
            and self.budget is not None
            and bool(self.allowed_tools)
            and bool(self.config.get("run_agent", True))
        )

    def _run_agent(self, ctx: PipelineContext, att, lookback, outcome, stored: set[str]) -> list[DomainEvent]:
        """Let the agent investigate with read tools; it may propose, never decide (R15)."""
        run, incident = ctx.run, ctx.incident
        tools = build_read_tools(
            run.id,
            run.window_start,
            run.window_end,
            lookback,
            self.logs,
            self.traces,
            self.changes,
            self.metrics,
        )
        served = {e.id for c in att.candidates for e in c.evidence} | {
            e.id for r in att.ruled_out for e in r.evidence
        }
        level = (lambda: self.autonomy(incident.id)) if self.autonomy else (lambda: incident.autonomy.value)
        result = run_agent(
            incident_id=incident.id,
            goal="Check the ranked attribution against the evidence and propose it, or ask the operator.",
            context={"attribution": to_jsonable(att), "service": incident.service},
            reasoning=self.reasoning,
            read_tools=tools,
            allowed_tools=list(self.allowed_tools or []),
            budget=AgentBudget.from_config(self.budget or {}),
            clock=self.clock,
            known_ids=served | stored,  # an id the agent cites must exist in this run's records
            flagged_ids={ref.id for ref, _ in outcome.injection},
            should_stop=lambda: self.stop_reason(incident.id),
            autonomy=level,
            allowed_actions=self.allowed_actions,
            prior_proposals=self.prior_proposals(incident.id),
        )
        events = [self._event(EventType.AGENT_STEP, to_jsonable(s)) for s in result.steps]
        events += [self._event(EventType.GUARDRAIL_TRIGGERED, g) for g in result.guardrail_events]
        if result.proposal is None:  # escalated, asked the operator, or a human took over
            note = f"agent stopped: {result.stopped}" + (
                f"; asks: {result.question}" if result.question else ""
            )
            ctx.attribution = dataclasses.replace(ctx.attribution, unknowns=[*ctx.attribution.unknowns, note])
        return events

    def _model_readings(self, att, inputs: AttributionInputs, outcome, served: set[str]):
        """The log lines no rule can read, then a second reading of the owner (statement section 7)."""
        exists = served.__contains__
        cited = {e.id for c in att.candidates for e in c.evidence} | {e.id for r in att.ruled_out for e in r.evidence}
        flagged = {ref.id for ref, _ in outcome.injection}
        logs = read_logs(att, inputs.logs, self.reasoning, exists, skip=cited | flagged,
                         limit=int(self.config.get("model_log_lines", 3)), query=inputs.queries.get("log"))
        att, events, models = logs.attribution, list(logs.events), list(logs.models)
        if self.config.get("second_reader", True):
            owner = check_owner(att, inputs.spans, outcome.bundle, outcome.profile.callee(), self.reasoning, exists)
            att, events, models = owner.attribution, events + owner.events, models + owner.models
        return att, events, models

    def run(self, ctx: PipelineContext) -> StageResult:
        run = ctx.run
        start, end = run.window_start, run.window_end
        # changes that took effect before the window can still be the cause
        lookback = start - timedelta(days=int(self.config.get("change_lookback_days", 7)))

        scope = _scope(ctx)
        indicator = self._indicator(scope)
        if indicator and indicator.get("threshold_le") and "threshold_ms" not in scope.detail:
            scope = dataclasses.replace(scope, detail={**scope.detail, "threshold_ms": f"{indicator['threshold_le']} ms"})
        samples: list[MetricSample] = []
        if self.metrics is not None:
            for name in self._metric_names(scope):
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
            scope=scope,
        )
        outcome = attribute(inputs, failure_window_points=int(self.config.get("failure_window_points", 60)))
        att = outcome.attribution
        guardrail_events: list[dict] = []
        served = {r.id for r in [*inputs.spans, *inputs.logs, *inputs.changes, *inputs.metrics]}
        if self.reasoning is not None:
            att, events_read, read_by = self._model_readings(att, inputs, outcome, served)
            guardrail_events += events_read
            cause_change = next((c for c in changes if att.cause and c.id == att.cause.change_event_id), None)
            att, enrich_events = enrich(att, self.reasoning, served.__contains__, cause_change)
            guardrail_events += enrich_events
            if read_by and att.produced_by == "rules":
                att = dataclasses.replace(att, produced_by=_produced_by(read_by[0]))
        learned: list[Applied] = []
        if self.learned_rules is not None:
            service = ctx.incident.service if ctx.incident is not None else None
            att, learned = apply_learning(att, self.learned_rules(), {c.id: c for c in changes}, service)
            notes = self.learned_rule_problems()
            if notes:
                att = dataclasses.replace(att, unknowns=[*att.unknowns, *notes])
        # a live backend that cut its answer at a limit says so: the evidence read is partial
        cut = [n for n in (getattr(self.logs, "limit_note", None), getattr(self.traces, "limit_note", None)) if n]
        if cut:
            att = dataclasses.replace(att, unknowns=[*att.unknowns, *cut])
        ctx.attribution = att

        events = [self._event(EventType.GUARDRAIL_TRIGGERED, p) for p in guardrail_events]
        events += [self._event(EventType.LEARNING_APPLIED, to_jsonable(a)) for a in learned]
        events += [
            self._event(EventType.INJECTION_FLAGGED, {"evidence": to_jsonable(ref), "matched": patterns})
            for ref, patterns in outcome.injection
        ]
        if ctx.incident is not None and self._agent_enabled():
            events += self._run_agent(ctx, att, lookback, outcome, served)
            att = ctx.attribution  # may carry the agent's stop note
        verdict_event = EventType.CAUSE_ATTRIBUTED if att.verdict == ATTRIBUTED else EventType.CAUSE_DECLINED
        events.append(
            self._event(
                verdict_event, {"attribution": to_jsonable(att), "missing_evidence": att.missing_evidence}
            )
        )
        if att.verdict == ATTRIBUTED:
            return StageResult(proceed=True, reason=att.narrative, events=events)
        return StageResult(proceed=False, reason=f"{att.verdict}: operator review needed", events=events)
