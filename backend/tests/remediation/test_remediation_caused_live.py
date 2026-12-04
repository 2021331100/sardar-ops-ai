"""Acceptance H end to end, the way production runs it. Owner: Ebratul.

HTTP replay -> outbox job -> worker -> all eight stages (Milon's ingest of the earlier remediation, Omi's
attribution) -> the plan. Attribution names the remediation that already ran as the cause; the ladder offers
no automatic step and the incident escalates with the evidence bundle. test_remediation_caused.py covers the
ladder half with the cause read from the fixture. Nothing names a record ID, a value or a time.
"""
from __future__ import annotations

import pytest
from test_api_flow import SRE, events
from test_metastable_live import client, drain  # noqa: F401  (client is a fixture)


def replay_H(client, seed: int | None) -> dict:  # noqa: F811
    body = {"reading": "corrected", **({"seed": seed} if seed is not None else {})}
    r = client.post("/api/scenarios/H/replay", json=body, headers=SRE)
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]
    assert drain(), "the replay queued no pipeline job"
    found = [i for i in client.get("/api/incidents").json() if i["run_id"] == run_id]
    assert len(found) == 1, f"H must open one incident, got {[i['signature'] for i in found]}"
    return found[0]


@pytest.mark.parametrize("seed", [None, pytest.param(7, marks=pytest.mark.slow)])
def test_H_live_remediation_cause_escalates_without_a_roll_back(client, seed):  # noqa: F811
    inc = replay_H(client, seed)
    attribution = client.get(f"/api/incidents/{inc['id']}/attribution").json()
    assert attribution["verdict"] == "attributed", attribution.get("narrative") or attribution
    cause = attribution["cause"]
    assert cause["source"] == "remediation", cause

    plans = client.get(f"/api/incidents/{inc['id']}/plans").json()
    assert plans, "the pipeline proposes a plan"
    plan = plans[-1]
    assert plan["ladder"]["basis"]["state"] == "remediation_caused"
    assert [a["kind"] for a in plan["actions"]] == ["escalate"]
    rb = next(s["reason"] for s in plan["ladder"]["skipped"] if s["kind"] == "roll_back")
    assert f"restores {cause['previous']}" in rb

    assert client.get(f"/api/incidents/{inc['id']}").json()["status"] == "ESCALATED"
    assert not events(client, inc["id"], "action_executed"), "nothing ran"
    bundle = events(client, inc["id"], "incident_escalated")[-1]["payload"]["evidence_bundle"]
    assert bundle["attribution"]["cause"]["source"] == "remediation"
    assert bundle["plan"]["id"] == plan["id"]
