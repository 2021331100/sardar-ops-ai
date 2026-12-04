"""Pipeline runner: stage order, chain ending, status changes between stages (sagor.md step 3). Owner: Sagor.

Stages here are fakes driven by what is in the context, not by scenario IDs.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

import pytest

from sardar.adapters.clock import FrozenClock
from sardar.adapters.store.migrate import migrate
from sardar.adapters.store.sqlite_store import SqliteStore
from sardar.domain.events import EventType as E
from sardar.domain.incidents import IncidentCommandService
from sardar.domain.pipeline import Pipeline, stage_event
from sardar.domain.types import Anomaly, Attribution, PipelineContext, ScenarioRun, StageResult, Status

T0 = datetime(2026, 12, 3, 20, 5, tzinfo=UTC)
RUN = ScenarioRun(id="RUN-0001", scenario="X", seed=7, reading="corrected",
                  window_start=T0, window_end=T0, sim_now=T0)


@dataclass
class Fake:
    name: str
    proceed: bool = True
    reason: str = "ok"
    anomaly: bool = False
    verdict: str | None = "unset"
    emit: str | None = None

    def run(self, ctx: PipelineContext) -> StageResult:
        if self.anomaly:
            ctx.anomaly = Anomaly(run_id=ctx.run.id, service="payments-api", kind="availability",
                                  signature="availability:payments-api", detected_at=T0, sli=None, detail={})
        if self.verdict != "unset":
            ctx.attribution = None if self.verdict is None else Attribution(
                verdict=self.verdict, cause=None, candidates=[], ruled_out=[], failure_mode=None, intent=None,
                intent_reason=None, missing_evidence=[], unknowns=[], narrative="", injection_flags=[],
                sources_searched=[], produced_by="rules")
        events = [stage_event(self.emit, {"stage": self.name})] if self.emit else []
        return StageResult(proceed=self.proceed, reason=self.reason, events=events)


@pytest.fixture()
def cmd(tmp_path) -> IncidentCommandService:
    db = tmp_path / "p.db"
    migrate(db)
    s = SqliteStore(db)
    return IncidentCommandService(s, s, s, FrozenClock(T0))


def chain(**over) -> list[Fake]:
    stages = {n: Fake(n) for n in ("collect", "observe", "correlate", "attribute", "decide", "remediate")}
    stages["observe"].anomaly = True
    stages["attribute"].verdict = "attributed"
    for name, fake in over.items():
        stages[name] = fake
    return list(stages.values())


def statuses(cmd, incident_id):
    return [e.payload["to"] for e in cmd.views.history(incident_id) if e.type == E.STATUS_CHANGED]


def test_no_anomaly_ends_chain_without_incident(cmd):
    out = Pipeline(chain(observe=Fake("observe", proceed=False, reason="no user-visible burn")), cmd).run(
        PipelineContext(RUN, None, None))
    assert out.stopped_at == "observe" and out.reason == "no user-visible burn"
    assert out.incident_id is None and cmd.views.list_incidents() == []


def test_full_forward_path_reaches_planning(cmd):
    out = Pipeline(chain(), cmd).run(PipelineContext(RUN, None, None))
    assert out.finished and out.completed[-1] == "remediate"
    assert statuses(cmd, out.incident_id) == ["ATTRIBUTING", "ATTRIBUTED", "PLANNING"]
    assert cmd.get(out.incident_id).status is Status.PLANNING


def test_events_before_incident_are_recorded_after_open(cmd):
    out = Pipeline(chain(observe=Fake("observe", anomaly=True, emit=E.AGENT_STEP)), cmd).run(
        PipelineContext(RUN, None, None))
    types = [e.type for e in cmd.views.history(out.incident_id)]
    assert types.index(E.INCIDENT_DETECTED) < types.index(E.AGENT_STEP)
    recorded = next(e for e in cmd.views.history(out.incident_id) if e.type == E.AGENT_STEP)
    assert recorded.entity_id == out.incident_id and recorded.id.startswith("EVT-")


@pytest.mark.parametrize("verdict", ["declined", "needs_choice", None])
def test_no_confident_cause_goes_to_review_and_stops(cmd, verdict):
    out = Pipeline(chain(attribute=Fake("attribute", verdict=verdict)), cmd).run(PipelineContext(RUN, None, None))
    assert out.stopped_at == "attribute" and out.reason.startswith("needs review")
    assert cmd.get(out.incident_id).status is Status.NEEDS_REVIEW
    assert "decide" not in out.completed


def test_resume_from_review_goes_back_to_attributing(cmd):
    first = Pipeline(chain(attribute=Fake("attribute", verdict="declined")), cmd).run(PipelineContext(RUN, None, None))
    incident = cmd.get(first.incident_id)
    out = Pipeline(chain(), cmd).run(PipelineContext(RUN, incident, None), start_at="correlate")
    assert out.completed[0] == "correlate"
    assert statuses(cmd, incident.id)[-3:] == ["ATTRIBUTING", "ATTRIBUTED", "PLANNING"]


def test_stage_can_end_chain_with_reason(cmd):
    out = Pipeline(chain(decide=Fake("decide", proceed=False, reason="nothing safe to do")), cmd).run(
        PipelineContext(RUN, None, None))
    assert out.stopped_at == "decide" and out.reason == "nothing safe to do"
    assert "remediate" not in out.completed


def test_same_signature_twice_joins_open_incident(cmd):
    a = Pipeline(chain(attribute=Fake("attribute", verdict="declined")), cmd).run(PipelineContext(RUN, None, None))
    b = Pipeline(chain(attribute=Fake("attribute", verdict="declined")), cmd).run(PipelineContext(RUN, None, None))
    assert a.incident_id == b.incident_id
    assert len(cmd.views.list_incidents()) == 1


def test_stage_order_is_enforced(cmd):
    with pytest.raises(ValueError):
        Pipeline([Fake("attribute"), Fake("observe")], cmd)
    with pytest.raises(ValueError):
        Pipeline([Fake("guess")], cmd)
