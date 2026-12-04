"""Acceptance M end to end, the way production runs it (issue #24, item 0). Owner: Ebratul.

"The revert succeeds but retries sustain the overload" -> "Cause removed, symptom persists; held load-shedding
step, no loop" (cases-part2.json M).

HTTP replay -> outbox job -> worker -> all eight stages (Omi's attribution included) -> the plan -> a human
approves the load shed -> verification. test_metastable.py covers the remediation half with a stand-in
attribution; this test has none. Nothing names a record ID, a SHA or a number: the expectations are
structural, so a fixture regenerated with another seed is held to the same.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from test_api_flow import AGENT, SRE, events

from sardar.adapters.store.migrate import migrate
from sardar.app import config, deps
from sardar.app.worker import BUILTIN_HANDLERS, Worker


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SARDAR_DB", str(tmp_path / "acceptance-m.db"))
    config.settings.cache_clear()
    deps._stores.clear()
    migrate(config.settings().db_path)
    from sardar.app.main import create_app

    yield TestClient(create_app(background=False))
    config.settings.cache_clear()
    deps._stores.clear()


def drain(max_jobs: int = 30) -> list[dict]:
    extra, _ = deps.extra_job_handlers()
    worker = Worker(deps.services(), {**BUILTIN_HANDLERS, **extra}, [], owner="acceptance-m", lease_seconds=60)
    done = []
    for _ in range(max_jobs):
        result = worker.process_once()
        if result is None:
            return done
        done.append(result)
    raise AssertionError(f"queue did not drain after {max_jobs} jobs: {done}")


def replay_M(client: TestClient) -> dict:
    r = client.post("/api/scenarios/M/replay", json={"reading": "corrected"}, headers=SRE)
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]
    jobs = drain()
    assert jobs, "the replay queued no pipeline job"
    found = [i for i in client.get("/api/incidents").json() if i["run_id"] == run_id]
    assert len(found) == 1, f"M must open one incident, got {[i['signature'] for i in found]}"
    return found[0]


def test_M_replay_opens_an_incident(client):
    """The part that works today: the replay reaches Detect and opens one incident."""
    inc = replay_M(client)
    assert inc["status"] not in ("OPEN", "DETECTED"), "the pipeline must move past detection"


@pytest.mark.xfail(
    reason="Omi's attribution declines M (issue #24 item 0, issue #19): it should name the Git change to the "
    "upstream's pool that a later Git change put back. Until then the incident stops in NEEDS_REVIEW and the "
    "remediation half never runs live; test_metastable.py covers that half with a stand-in attribution.",
    strict=False,
)
def test_M_live_cause_removed_symptom_persists_gives_a_held_load_shed(client):
    inc = replay_M(client)
    attribution = client.get(f"/api/incidents/{inc['id']}/attribution").json()
    assert attribution["verdict"] == "attributed", attribution.get("narrative") or attribution
    cause = attribution["cause"]
    assert cause and cause["field"], "the cause is a field of a mesh object"

    plans = client.get(f"/api/incidents/{inc['id']}/plans").json()
    plan = plans[-1] if plans else client.post(f"/api/incidents/{inc['id']}/plans", headers=AGENT).json()["plan"]
    assert plan["ladder"]["basis"]["state"] == "cause_removed_symptom_persists"
    kinds = [a["kind"] for a in plan["actions"]]
    assert "roll_back" not in kinds and "open_revert_pr" not in kinds, "the same revert is never offered again"
    shed = next(a for a in plan["actions"] if a["id"] == plan["primary_action_id"])
    assert shed["kind"] == "load_shed"
    assert shed["args"]["cause"]["field"] == cause["field"]
    assert {"blast_radius", "approval"} <= {d["guard"] for d in shed["gate"] if d["verdict"] == "require_approval"}

    # held for a human; once approved it runs once and verification recovers, with no loop
    client.post(f"/api/incidents/{inc['id']}/approvals", headers=SRE,
                json={"action_id": shed["id"], "decision": "approve", "rationale": "drain the upstream queue"})
    r = client.post(f"/api/incidents/{inc['id']}/actions", headers=SRE,
                    json={"plan_id": plan["id"], "action_id": shed["id"], "idempotency_key": "m-live-shed"})
    assert r.json()["outcome"] == "applied", r.text
    drain()
    incident = client.get(f"/api/incidents/{inc['id']}").json()
    if incident["status"] == "VERIFYING":
        client.post(f"/api/incidents/{inc['id']}/verification", headers=AGENT)
    verified = events(client, inc["id"], "recovery_verified")
    assert verified and verified[-1]["payload"]["verification"]["cause_removed"]
    assert len(events(client, inc["id"], "plan_proposed")) == 1, "one plan, one step: no loop"
