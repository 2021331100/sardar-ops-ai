"""Shared helpers for Omi's acceptance tests (A, I, J, K, L, P, Q, R). Owner: Omi.

Every case goes the whole way for attribution: fixture -> ACL ingest into the evidence
store -> Correlate + Attribute through the real pipeline runner and IncidentCommand ->
HTTP reads. Expected values come from the organizer's case files or from the fixture's
own records, never typed in here. Each case also runs on a freshly generated seed
(``make_fixtures.py --seed 7``), as the judges will.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sardar.adapters.logs.evidence import EvidenceRepo
from sardar.adapters.reasoning.fixture_signals import FixtureSignals
from sardar.adapters.store.migrate import migrate
from sardar.adapters.traces.otlp import parse_ts
from sardar.app import config, deps
from sardar.domain.attribution.stage import AttributeStage
from sardar.domain.correlate.stage import CorrelateStage
from sardar.domain.pipeline import Pipeline
from sardar.domain.types import Anomaly, PipelineContext, ScenarioRun

REPO = Path(__file__).resolve().parents[3]
PSET = REPO / "pset_final"
CASES = PSET / "tests" / "acceptance"
SRE = {"X-Role": "sre", "X-Actor": "sre-demo"}
RUN = "RUN-0001"
FRESH_SEED = 7


def case(file: str, case_id: str) -> dict:
    path = CASES / file
    if not path.exists():
        pytest.skip("organizer acceptance cases not present")
    data = json.loads(path.read_text(encoding="utf-8"))
    return next(c for c in data["cases"] if c["id"] == case_id)


@pytest.fixture(scope="session")
def fresh_fixtures(tmp_path_factory) -> Path:
    tool = PSET / "tools" / "make_fixtures.py"
    if not tool.exists():
        pytest.skip("organizer fixture generator not present")
    out = tmp_path_factory.mktemp(f"seed{FRESH_SEED}")
    subprocess.run(
        [sys.executable, str(tool), "--out", str(out), "--seed", str(FRESH_SEED)],
        check=True,
        capture_output=True,
    )
    return out


@pytest.fixture(params=["organizer", f"seed-{FRESH_SEED}"])
def fixtures(request, fresh_fixtures) -> Path:
    if request.param == "organizer":
        if not (PSET / "fixtures").exists():
            pytest.skip("organizer fixtures not present")
        return PSET / "fixtures"
    return fresh_fixtures


def load(root: Path, rel: str) -> dict:
    return json.loads((root / rel).read_text(encoding="utf-8"))


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("SARDAR_DB", str(tmp_path / "acceptance.db"))
    config.settings.cache_clear()
    migrate(config.settings().db_path)
    from sardar.app.main import create_app

    yield TestClient(create_app()), deps.incident_command(), EvidenceRepo(config.settings().db_path)
    config.settings.cache_clear()


def run_case(env, data: dict, *, service: str = "payments-api", **stage_kw) -> str:
    """Ingest, open an incident, run Correlate + Attribute; returns the incident id."""
    _, svc, repo = env
    repo.ingest(RUN, data)
    start, end = parse_ts(data["window"]["start"]), parse_ts(data["window"]["end"])
    anomaly = Anomaly(
        RUN, service, "availability", f"availability:{service}", datetime(2026, 12, 4, tzinfo=UTC), None, {}
    )
    incident = svc.open(anomaly, "auto-agent")
    stage = AttributeStage(
        repo.logs, repo.traces, repo.changes(RUN), metrics=FixtureSignals(data, RUN), **stage_kw
    )
    ctx = PipelineContext(
        run=ScenarioRun(RUN, "T", None, "corrected", start, end, end), incident=incident, anomaly=anomaly
    )
    Pipeline([CorrelateStage(repo.logs, repo.traces), stage], svc).run(ctx, start_at="correlate")
    return incident.id


def agent_kw(reasoning) -> dict:
    """Stage arguments that turn the bounded agent on, wired as in production (config/agent.yaml)."""
    from sardar.adapters.reasoning.wiring import (
        allowed_agent_tools,
        allowed_plan_actions,
        prior_proposals,
        takeover_reason,
    )
    from sardar.app.config import load_yaml

    cfg = load_yaml("agent")
    return {
        "reasoning": reasoning,
        "clock": deps.clock(),
        "budget": cfg["budgets"],
        "allowed_tools": allowed_agent_tools(cfg),
        "allowed_actions": allowed_plan_actions(cfg),
        "stop_reason": lambda i: takeover_reason(deps.store(), i),
        "prior_proposals": lambda i: prior_proposals(deps.store(), i),
    }


def rerun_attribute(env, data: dict, inc: str, **stage_kw) -> None:
    """Run the attribute stage again on an open incident (a worker retry or re-attribution)."""
    _, svc, repo = env
    start, end = parse_ts(data["window"]["start"]), parse_ts(data["window"]["end"])
    ctx = PipelineContext(
        run=ScenarioRun(RUN, "T", None, "corrected", start, end, end), incident=svc.get(inc), anomaly=None
    )
    stage = AttributeStage(
        repo.logs, repo.traces, repo.changes(RUN), metrics=FixtureSignals(data, RUN), **stage_kw
    )
    for e in stage.run(ctx).events:
        svc.record(inc, e.type, e.actor, e.role, e.payload)


def attribution(client: TestClient, inc: str) -> dict:
    r = client.get(f"/api/incidents/{inc}/attribution")
    assert r.status_code == 200, r.text
    return r.json()


def history(client: TestClient, inc: str) -> list[dict]:
    return client.get(f"/api/history/{inc}").json()


def change_record(client: TestClient, change_id: str) -> dict:
    r = client.get(f"/api/evidence/change/{change_id}", params={"run_id": RUN})
    assert r.status_code == 200, r.text
    return r.json()["record"]


def assert_every_reference_opens(client: TestClient, att: dict) -> None:
    refs = [e for c in att["candidates"] for e in c["evidence"]]
    refs += [e for r in att["ruled_out"] for e in r["evidence"]] + att["injection_flags"]
    for ref in refs:
        if ref["kind"] in ("metric", "query"):
            continue  # metric samples are served by the observations API
        r = client.get(f"/api/evidence/{ref['kind']}/{ref['id']}", params={"run_id": RUN})
        assert r.status_code == 200, ref


NO_ACTION = {"plan_proposed", "action_executed", "action_replayed", "approval_granted", "incident_resolved"}
