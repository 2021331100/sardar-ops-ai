"""Attribution, evidence and revisions API over a real SQLite store.

The fixture is ingested through the ACLs, the AttributeStage runs on the SQLite
adapters and writes through the IncidentCommand port, then the API serves it.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from sardar.adapters.logs.evidence import EvidenceRepo
from sardar.adapters.store.migrate import migrate
from sardar.adapters.traces.otlp import parse_ts
from sardar.app import config, deps
from sardar.domain.attribution.stage import AttributeStage
from sardar.domain.correlate.stage import CorrelateStage
from sardar.domain.pipeline import Pipeline
from sardar.domain.types import Anomaly, EvidenceKind, PipelineContext, ScenarioRun

SRE = {"X-Role": "sre", "X-Actor": "sre-demo"}
AGENT = {"X-Role": "agent", "X-Actor": "auto-agent"}
RUN = "RUN-0001"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("SARDAR_DB", str(tmp_path / "api.db"))
    config.settings.cache_clear()
    migrate(config.settings().db_path)
    from sardar.app.main import create_app

    yield TestClient(create_app()), deps.incident_command(), EvidenceRepo(config.settings().db_path)
    config.settings.cache_clear()


def attribute_fixture(svc, repo, data):
    repo.ingest(RUN, data)
    start, end = parse_ts(data["window"]["start"]), parse_ts(data["window"]["end"])
    anomaly = Anomaly(
        RUN,
        "payments-api",
        "availability",
        "availability:payments-api",
        datetime(2026, 12, 4, tzinfo=UTC),
        None,
        {},
    )
    incident = svc.open(anomaly, "auto-agent")
    run = ScenarioRun(RUN, "T", None, "corrected", start, end, end)
    ctx = PipelineContext(run=run, incident=incident, anomaly=anomaly)
    stages = [
        CorrelateStage(repo.logs, repo.traces),
        AttributeStage(repo.logs, repo.traces, repo.changes(RUN)),
    ]
    Pipeline(stages, svc).run(ctx, start_at="correlate")  # the runner records events and moves status
    return incident.id


@pytest.fixture()
def scenario_A(load_fixture):
    return load_fixture("corrected/scenario-A.compact.json")


def test_attribution_and_every_cited_record_opens(env, scenario_A):
    client, svc, repo = env
    inc = attribute_fixture(svc, repo, scenario_A)
    att = client.get(f"/api/incidents/{inc}/attribution").json()
    assert att["verdict"] == "attributed" and att["review_state"] == "unconfirmed"
    assert client.get(f"/api/incidents/{inc}").json()["status"] == "ATTRIBUTED"
    refs = att["cause"]["evidence"] + [e for r in att["ruled_out"] for e in r["evidence"]]
    assert {r["kind"] for r in refs} >= {"log", "span", "change"}
    for ref in refs:
        if ref["kind"] == EvidenceKind.METRIC.value:
            continue  # served by the observations API
        r = client.get(f"/api/evidence/{ref['kind']}/{ref['id']}", params={"run_id": RUN})
        assert r.status_code == 200, ref
        assert r.json()["record"]["id"] == ref["id"] and r.json()["query"]


def test_unknown_evidence_is_not_found_never_substituted(env, scenario_A):
    client, svc, repo = env
    attribute_fixture(svc, repo, scenario_A)
    r = client.get("/api/evidence/log/LOG-DOES-NOT-EXIST")
    assert r.status_code == 404 and "LOG-DOES-NOT-EXIST" in r.json()["message"]
    assert client.get("/api/evidence/thing/x").status_code == 422


def test_revisions_and_changes(env, scenario_A):
    client, svc, repo = env
    inc = attribute_fixture(svc, repo, scenario_A)
    cause_id = client.get(f"/api/incidents/{inc}/attribution").json()["cause"]["change_event_id"]
    changes = client.get("/api/changes", params={"run_id": RUN}).json()
    assert changes["sources_searched"]
    cause = next(c for c in changes["changes"] if c["id"] == cause_id)
    if cause["path"]:
        revs = client.get("/api/revisions", params={"path": cause["path"]}).json()
        assert cause_id in [x["id"] for x in revs]
    assert client.get("/api/revisions", params={"path": "no/such/file.yaml"}).status_code == 404


def test_confirm_needs_a_human_and_is_recorded(env, scenario_A):
    client, svc, repo = env
    inc = attribute_fixture(svc, repo, scenario_A)
    body = {"action": "confirm", "rationale": "matches the overflow counters"}
    assert client.post(f"/api/incidents/{inc}/attribution", json=body, headers=AGENT).status_code == 403
    r = client.post(f"/api/incidents/{inc}/attribution", json=body, headers=SRE)
    assert r.status_code == 200
    assert client.get(f"/api/incidents/{inc}/attribution").json()["review_state"] == "confirmed"
    types = [e["type"] for e in client.get(f"/api/history/{inc}").json()]
    assert "cause_confirmed" in types and "cause_attributed" in types


def test_correct_replaces_the_cause_and_keeps_before(env, scenario_A):
    client, svc, repo = env
    inc = attribute_fixture(svc, repo, scenario_A)
    before = client.get(f"/api/incidents/{inc}/attribution").json()
    body = {
        "action": "correct",
        "rationale": "the pool size was the real limit",
        "correction": {
            "object_ref": before["cause"]["object_ref"],
            "field": "spec.x",
            "previous": "1",
            "current": "2",
        },
    }
    r = client.post(f"/api/incidents/{inc}/attribution", json=body, headers=SRE)
    assert r.status_code == 200 and r.json()["cause"]["field"] == "spec.x"
    after = client.get(f"/api/incidents/{inc}/attribution").json()
    assert after["review_state"] == "corrected"
    event = next(e for e in client.get(f"/api/history/{inc}").json() if e["type"] == "cause_corrected")
    assert event["payload"]["before"]["cause"]["field"] == before["cause"]["field"]


def test_correct_without_cause_and_decline_after_attributed_are_refused(env, scenario_A):
    client, svc, repo = env
    inc = attribute_fixture(svc, repo, scenario_A)
    r = client.post(
        f"/api/incidents/{inc}/attribution", json={"action": "correct", "rationale": "x"}, headers=SRE
    )
    assert r.status_code == 422
    r = client.post(
        f"/api/incidents/{inc}/attribution", json={"action": "decline", "rationale": "x"}, headers=SRE
    )
    assert r.status_code == 422 and "ATTRIBUTED" in r.json()["message"]


def test_declined_incident_can_be_named_by_operator(env, load_fixture):
    client, svc, repo = env
    inc = attribute_fixture(svc, repo, load_fixture("advanced/scenario-P.json"))
    assert client.get(f"/api/incidents/{inc}").json()["status"] == "NEEDS_REVIEW"
    body = {
        "action": "correct",
        "rationale": "found it in the audit log",
        "correction": {"object_ref": "DestinationRule/ledger-service", "field": "spec.y"},
    }
    assert client.post(f"/api/incidents/{inc}/attribution", json=body, headers=SRE).status_code == 200
    assert client.get(f"/api/incidents/{inc}").json()["status"] == "ATTRIBUTED"


def test_no_attribution_yet_is_not_found(env):
    client, svc, _ = env
    a = Anomaly(RUN, "x", "availability", "availability:x", datetime(2026, 12, 4, tzinfo=UTC), None, {})
    inc = svc.open(a, "auto-agent")
    assert client.get(f"/api/incidents/{inc.id}/attribution").status_code == 404


def test_deps_builds_the_attribute_stage_with_its_ports(env, scenario_A, monkeypatch):
    _, svc, repo = env
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    pipeline = deps.build_pipeline(deps.services())
    stage = next(s for s in pipeline.stages if s.name == "attribute")
    assert stage.reasoning is not None and stage.logs is not None
    inc = attribute_fixture(svc, repo, scenario_A)  # ingest for the run, then use the wired stage
    incident = svc.get(inc)
    run = ScenarioRun(
        RUN,
        "T",
        None,
        "corrected",
        parse_ts(scenario_A["window"]["start"]),
        parse_ts(scenario_A["window"]["end"]),
        parse_ts(scenario_A["window"]["end"]),
    )
    ctx = PipelineContext(run=run, incident=incident, anomaly=None)
    result = stage.run(ctx)
    assert ctx.attribution.verdict == "attributed" and result.proceed
    assert ctx.attribution.sources_searched  # the change source answered for this run


def test_correlation_summary_is_in_the_agent_history(env, scenario_A):
    client, svc, repo = env
    inc = attribute_fixture(svc, repo, scenario_A)
    steps = [
        e
        for e in client.get(f"/api/history/{inc}", params={"category": "agent"}).json()
        if e["type"] == "agent_step"
    ]
    assert steps and steps[0]["payload"]["stage"] == "correlate"
    assert steps[0]["payload"]["result"]["failing_calls"] > 0
    assert len(steps[0]["payload"]["input_digest"]) == 12


# ---- agent: trajectory and takeover ---------------------------------------------


def agent_stage(svc, repo):
    from sardar.adapters.reasoning.rules_adapter import RulesReasoning
    from sardar.adapters.reasoning.wiring import takeover_reason
    from sardar.app.config import load_yaml

    cfg = load_yaml("agent")
    return AttributeStage(
        repo.logs,
        repo.traces,
        repo.changes(RUN),
        reasoning=RulesReasoning(),
        clock=deps.clock(),
        budget=cfg["budgets"],
        allowed_tools=[*cfg["tools"]["read"], *cfg["tools"]["propose"]],
        stop_reason=lambda i: takeover_reason(deps.store(), i),
    )


def run_with_agent(svc, repo, data):
    repo.ingest(RUN, data)
    start, end = parse_ts(data["window"]["start"]), parse_ts(data["window"]["end"])
    anomaly = Anomaly(
        RUN,
        "payments-api",
        "availability",
        "availability:payments-api",
        datetime(2026, 12, 4, tzinfo=UTC),
        None,
        {},
    )
    incident = svc.open(anomaly, "auto-agent")
    ctx = PipelineContext(
        run=ScenarioRun(RUN, "T", None, "corrected", start, end, end), incident=incident, anomaly=anomaly
    )
    Pipeline([CorrelateStage(repo.logs, repo.traces), agent_stage(svc, repo)], svc).run(
        ctx, start_at="correlate"
    )
    return incident.id


def test_trajectory_shows_every_agent_step(env, scenario_A):
    client, svc, repo = env
    inc = run_with_agent(svc, repo, scenario_A)
    body = client.get(f"/api/incidents/{inc}/trajectory").json()
    tools = [s["tool"] for s in body["steps"]]
    assert tools == ["correlate", "list_changes", "query_logs", "propose_attribution"]
    assert body["taken_over"] is None
    assert client.get(f"/api/incidents/{inc}").json()["status"] == "ATTRIBUTED"


def test_takeover_needs_a_human_is_idempotent_and_stops_the_agent(env, scenario_A):
    client, svc, repo = env
    inc = run_with_agent(svc, repo, scenario_A)
    body = {"reason": "I will drive this one"}
    assert client.post(f"/api/incidents/{inc}/agent/takeover", json=body, headers=AGENT).status_code == 403
    first = client.post(f"/api/incidents/{inc}/agent/takeover", json=body, headers=SRE).json()
    assert first["taken_over"] == "taken over by sre-demo"
    again = client.post(f"/api/incidents/{inc}/agent/takeover", json=body, headers=SRE).json()
    assert len(again["steps"]) == len(first["steps"])  # second takeover adds nothing
    # a later agent run stops before its first step
    incident = svc.get(inc)
    stage = agent_stage(svc, repo)
    run = ScenarioRun(
        RUN,
        "T",
        None,
        "corrected",
        parse_ts(scenario_A["window"]["start"]),
        parse_ts(scenario_A["window"]["end"]),
        parse_ts(scenario_A["window"]["end"]),
    )
    ctx = PipelineContext(run=run, incident=incident, anomaly=None)
    result = stage.run(ctx)
    assert not [e for e in result.events if e.type == "agent_step"]
    assert any("taken over" in u for u in ctx.attribution.unknowns)


def test_trajectory_of_unknown_incident_is_not_found(env):
    client, _, _ = env
    assert client.get("/api/incidents/INC-9999/trajectory").status_code == 404
