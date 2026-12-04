"""Learn (R14): a correction with a rule visibly changes the next decision; calibration; review.

Values such as the author come from the fixture's own records, never hard-coded.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from sardar.adapters.logs.evidence import EvidenceRepo
from sardar.adapters.reasoning.learning_store import LearningStore
from sardar.adapters.store.migrate import migrate
from sardar.adapters.traces.otlp import parse_ts
from sardar.app import config, deps
from sardar.domain.attribution.stage import AttributeStage
from sardar.domain.correlate.stage import CorrelateStage
from sardar.domain.learn.rules import LearnedRule, apply_learning
from sardar.domain.pipeline import Pipeline
from sardar.domain.types import Anomaly, PipelineContext, ScenarioRun

SRE = {"X-Role": "sre", "X-Actor": "sre-demo"}
AGENT = {"X-Role": "agent", "X-Actor": "auto-agent"}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("SARDAR_DB", str(tmp_path / "learn.db"))
    config.settings.cache_clear()
    migrate(config.settings().db_path)
    from sardar.app.main import create_app

    db = config.settings().db_path
    yield TestClient(create_app()), deps.incident_command(), EvidenceRepo(db), LearningStore(db)
    config.settings.cache_clear()


@pytest.fixture()
def scenario_A(load_fixture):
    return load_fixture("corrected/scenario-A.compact.json")


def run_incident(svc, repo, learning, data, run_id, service):
    repo.ingest(run_id, data)
    start, end = parse_ts(data["window"]["start"]), parse_ts(data["window"]["end"])
    anomaly = Anomaly(
        run_id,
        service,
        "availability",
        f"availability:{service}",
        datetime(2026, 12, 4, tzinfo=UTC),
        None,
        {},
    )
    incident = svc.open(anomaly, "auto-agent")
    stage = AttributeStage(repo.logs, repo.traces, repo.changes(run_id), learned_rules=learning.rules)
    ctx = PipelineContext(
        run=ScenarioRun(run_id, "T", None, "corrected", start, end, end), incident=incident, anomaly=anomaly
    )
    Pipeline([CorrelateStage(repo.logs, repo.traces), stage], svc).run(ctx, start_at="correlate")
    return incident.id


def test_intent_rule_changes_the_next_decision(env, scenario_A):
    client, svc, repo, learning = env
    first = run_incident(svc, repo, learning, scenario_A, "RUN-0001", "payments-api")
    att = client.get(f"/api/incidents/{first}/attribution").json()
    before_intent = att["intent"]
    cause = repo.changes().get("RUN-0001", att["cause"]["change_event_id"])
    learned_intent = "mistake" if before_intent == "deliberate_mitigation" else "deliberate_mitigation"
    rule = {"kind": "intent", "author": cause.author, "intent": learned_intent}
    r = client.post(
        f"/api/incidents/{first}/attribution",
        headers=SRE,
        json={
            "action": "confirm",
            "rationale": "this author's changes are planned mitigations",
            "rule": rule,
        },
    )
    assert r.status_code == 200

    second = run_incident(svc, repo, learning, scenario_A, "RUN-0002", "payments-gateway")
    after = client.get(f"/api/incidents/{second}/attribution").json()
    assert after["intent"] == learned_intent != before_intent
    assert "operator correction COR-0001" in after["intent_reason"]
    history = client.get(f"/api/history/{second}").json()
    applied = [e for e in history if e["type"] == "learning_applied"]
    assert applied and applied[0]["payload"]["correction_id"] == "COR-0001"
    corrections = client.get("/api/learn/corrections").json()
    assert corrections[0]["id"] == "COR-0001" and corrections[0]["applied"][0]["incident_id"] == second


def test_exclude_object_rule_declines_instead_of_guessing(env, scenario_A):
    client, svc, repo, learning = env
    first = run_incident(svc, repo, learning, scenario_A, "RUN-0001", "payments-api")
    obj = client.get(f"/api/incidents/{first}/attribution").json()["cause"]["object_ref"]
    client.post(
        f"/api/incidents/{first}/attribution",
        headers=SRE,
        json={
            "action": "confirm",
            "rationale": "not on the edge path",
            "rule": {"kind": "exclude_object", "object_ref": obj},
        },
    )
    second = run_incident(svc, repo, learning, scenario_A, "RUN-0002", "payments-gateway")
    after = client.get(f"/api/incidents/{second}/attribution").json()
    assert after["verdict"] == "declined" and after["cause"] is None
    assert any("COR-0001" in r["reason"] for r in after["ruled_out"])
    assert client.get(f"/api/incidents/{second}").json()["status"] == "NEEDS_REVIEW"


def test_bad_rule_is_refused_and_nothing_is_written(env, scenario_A):
    client, svc, repo, learning = env
    inc = run_incident(svc, repo, learning, scenario_A, "RUN-0001", "payments-api")
    r = client.post(
        f"/api/incidents/{inc}/attribution",
        headers=SRE,
        json={"action": "confirm", "rationale": "x", "rule": {"kind": "intent"}},
    )
    assert r.status_code == 422
    assert learning.corrections() == []
    assert "cause_confirmed" not in [e["type"] for e in client.get(f"/api/history/{inc}").json()]


def test_rules_are_scoped_by_service():
    rule = LearnedRule.from_dict(
        "COR-0001", "r", {"kind": "exclude_object", "object_ref": "X/y", "service": "other"}
    )
    from sardar.domain.types import Attribution, Candidate

    cand = Candidate("X/y", "f", "1", "2", "CHG-1", "git", "m", 1, "r", [])
    att = Attribution(
        "attributed", cand, [cand], [], "pool_overflow", None, None, [], [], "n", [], [], "rules"
    )
    same, applied = apply_learning(att, [rule], {}, "payments-api")
    assert same == att and applied == []


def test_calibration_is_measured_stored_and_labelled(env):
    client, *_ = env
    assert client.get("/api/learn/calibration").json() == []
    assert client.post("/api/learn/calibration", headers=AGENT).status_code == 403
    run = client.post("/api/learn/calibration", params={"seed": 7}, headers=SRE).json()
    assert run["label"] == "measured, seed 7" and run["id"] == "CAL-0001"
    assert run["evidence_path_validity"]["value"] == 1.0
    assert run["correct_abstention_rate"]["denominator"] >= 1
    assert all(c["unresolved"] == [] for c in run["cases"])
    assert client.get("/api/learn/calibration").json()[0]["id"] == "CAL-0001"


def test_review_is_markdown_from_the_record(env, scenario_A):
    client, svc, repo, learning = env
    inc = run_incident(svc, repo, learning, scenario_A, "RUN-0001", "payments-api")
    r = client.get(f"/api/incidents/{inc}/review")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    text = r.text
    assert text.startswith(f"# Post-incident review: {inc}")
    for section in ("## Cause", "## What worked and what did not", "## Timeline"):
        assert section in text
    assert "cause_attributed" in text
    assert client.get("/api/incidents/INC-9999/review").status_code == 404


def test_learn_stage_states_what_is_open_and_writes_nothing(env, scenario_A):
    from sardar.domain.learn.stage import LearnStage

    client, svc, repo, learning = env
    inc = run_incident(svc, repo, learning, scenario_A, "RUN-0001", "payments-api")
    before = client.get(f"/api/history/{inc}").json()
    ctx = PipelineContext(run=None, incident=svc.get(inc), anomaly=None, attribution=svc.get(inc).attribution)
    out = LearnStage().run(ctx)
    assert out.proceed and out.events == []
    assert "review unconfirmed" in out.reason and f"/incidents/{inc}/review" in out.reason
    assert client.get(f"/api/history/{inc}").json() == before
