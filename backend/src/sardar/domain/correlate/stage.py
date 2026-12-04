"""Correlate stage (owner: Omi): join the run's spans and logs and report what joined and what did not.

The join itself is re-done by the attribute stage from the same ports, so this stage
keeps no state; it returns an ``agent_step`` event that shows the operator the evidence
picture before any cause is named, including every failed join as a gap (R9).
"""

from __future__ import annotations

import importlib
from dataclasses import asdict

from sardar.domain.agent.trajectory import step
from sardar.domain.codec import to_jsonable
from sardar.domain.correlate.join import correlate
from sardar.domain.events import EventType
from sardar.domain.pipeline import stage_event
from sardar.domain.ports import LogQuery, TraceQuery
from sardar.domain.types import PipelineContext, StageResult

WIRING = "sardar.adapters.reasoning.wiring:correlation_ports"


class CorrelateStage:
    name = "correlate"

    def __init__(self, logs: LogQuery | None = None, traces: TraceQuery | None = None) -> None:
        self.logs = logs
        self.traces = traces

    @classmethod
    def from_services(cls, services) -> CorrelateStage:
        module, _, attr = WIRING.partition(":")
        return cls(**getattr(importlib.import_module(module), attr)(services))

    def run(self, ctx: PipelineContext) -> StageResult:
        if self.logs is None or self.traces is None:
            return StageResult(proceed=True, reason="no evidence ports configured", events=[])
        run = ctx.run
        spans = self.traces.search(run.id, run.window_start, run.window_end)
        logs = self.logs.search(run.id, run.window_start, run.window_end)
        bundle = correlate([asdict(s) for s in spans], [asdict(x) for x in logs])
        summary = (
            f"{len(spans)} spans, {len(logs)} log lines; {len(bundle.failing_calls)} failing calls, "
            f"{len(bundle.orphan_client_spans)} never reached the callee, {len(bundle.gaps)} join gap(s)"
        )
        result = {
            "failing_calls": len(bundle.failing_calls),
            "callees": bundle.callee_counts(),
            "orphan_client_spans": bundle.orphan_client_spans,
            "gaps": bundle.gaps,
            "joined_log_ids": bundle.joined_log_ids,
        }
        events = []
        if ctx.incident is not None:
            record = step(
                incident_id=ctx.incident.id,
                number=0,
                stage=self.name,
                summary=summary,
                at=run.sim_now,
                inputs={"run_id": run.id, "spans": [s.id for s in spans], "logs": [x.id for x in logs]},
                result=result,
                tool="correlate",
                args={"run_id": run.id, "query": self.traces.describe_query(run_id=run.id)},
            )
            events.append(
                stage_event(
                    EventType.AGENT_STEP,
                    {**to_jsonable(record), "result": result},
                    actor="sardar-correlate",
                    role="agent",
                )
            )
        return StageResult(proceed=True, reason=summary, events=events)
