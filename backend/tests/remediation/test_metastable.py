"""Metastable retry storm (R12, acceptance case M): "cause removed, symptom persists" -> a held
load-shedding step, never the same revert again and never a loop. Owner: Ebratul.

Everything is read from the fixture: the cause is the Git change to the ledger pool that a later Git
change put back, the revert's SHA and the error rates come from the run's own change events and
counters, so another seed works the same way.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from test_api_flow import AGENT, FIXTURES, SRE, events, open_attributed, primary, status

from sardar.adapters.remediation.sim_probe import SimTelemetryProbe
from sardar.app import deps
from sardar.domain.events import EventType as E
from sardar.domain.remediation.ports import RunInfo
from sardar.domain.types import Anomaly, Status


def _scenario_file(scenario: str, root: Path = FIXTURES) -> Path:
    advanced = Path(root) / "advanced"
    index = json.loads((advanced / "index.json").read_text())
    entries = index if isinstance(index, list) else index.get("scenarios", index.get("files", []))
    for entry in entries:
        if isinstance(entry, dict) and entry.get("id") == scenario:
            return advanced / entry.get("file", f"scenario-{scenario}.json")
    return advanced / f"scenario-{scenario}.json"


def open_storm(services, scenario: str = "M", run_id: str = "RUN-0201", root: Path = FIXTURES) -> tuple[str, dict]:
    """Stand-in for Omi's attribution: the latest Git change to a field that a later Git change put back."""
    data = json.loads(_scenario_file(scenario, root).read_text())
    start = datetime.fromisoformat(data["window"]["start"])
    end = datetime.fromisoformat(data["window"]["end"])
    info = RunInfo(run_id, scenario, "corrected", start, end, end)
    services.runs.register(info)
    snap = services.remediation.feed.snapshot(info)
    git = sorted((c for c in snap.changes if c.source == "git" and c.field and c.at <= end), key=lambda c: c.at)
    pairs = [(c, r) for c in git for r in git
             if r.at > c.at and r.path == c.path and r.field == c.field and str(r.current) == str(c.previous)]
    cause, revert = pairs[-1]
    svc = deps.incident_command()
    inc = svc.open(Anomaly(run_id, "payments-api", "availability", f"availability:payments-api:{run_id}",
                           datetime.now(UTC), None, {}), "auto-agent")
    svc.transition(inc.id, Status.ATTRIBUTING, "attributing", "auto-agent", "agent")
    attribution = {
        "verdict": "attributed", "failure_mode": "pool_overflow", "intent": "unknown", "intent_reason": None,
        "cause": {"object_ref": f"{cause.object_kind}/{cause.object_name}", "field": cause.field,
                  "previous": cause.previous, "current": cause.current, "change_event_id": cause.id,
                  "source": "git", "mechanism": "UO pool overflow", "rank": 1, "reason": "test", "evidence": []},
        "candidates": [], "ruled_out": [], "missing_evidence": [], "unknowns": [], "narrative": "",
        "injection_flags": [], "sources_searched": ["git"], "produced_by": "rules",
    }
    svc.record(inc.id, E.CAUSE_ATTRIBUTED, "auto-agent", "agent", {"attribution": attribution})
    svc.transition(inc.id, Status.ATTRIBUTED, "cause attributed", "auto-agent", "agent")
    return inc.id, {"cause": cause, "revert": revert, "info": info}


def test_M_cause_removed_symptom_persists_gives_a_held_load_shed_not_the_same_revert(env):
    flow_M(*env)


def flow_M(client, services, root: Path = FIXTURES):
    inc, ctx = open_storm(services, root=root)
    cause, revert = ctx["cause"], ctx["revert"]

    out = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()
    plan = out["plan"]
    basis = plan["ladder"]["basis"]
    assert basis["state"] == "cause_removed_symptom_persists"
    assert revert.sha in basis["state_note"] and "retries" in basis["state_note"]

    kinds = [a["kind"] for a in plan["actions"]]
    assert "roll_back" not in kinds and "open_revert_pr" not in kinds, "the same revert is never offered again"
    skipped = {s["kind"]: s["reason"] for s in plan["ladder"]["skipped"]}
    assert "already tried" in skipped["roll_back"] and revert.sha in skipped["roll_back"]

    shed = primary(plan)
    assert shed["kind"] == "load_shed" and shed["target"] == f"service:{cause.object_name}"
    assert shed["args"]["cause"]["restored_value"] == cause.previous
    assert shed["blast_radius"] == "multi_service"
    holds = {d["guard"] for d in shed["gate"] if d["verdict"] == "require_approval"}
    assert {"blast_radius", "approval"} <= holds, "rejecting traffic on purpose is always a human decision"
    assert out["next"] == "awaiting_approval" and status(client, inc) == "AWAITING_APPROVAL"

    # the agent alone cannot shed load
    body = {"plan_id": plan["id"], "action_id": shed["id"], "idempotency_key": "m-shed-1", "dry_run": False}
    r = client.post(f"/api/incidents/{inc}/actions", headers=AGENT, json=body)
    assert r.status_code == 409 and r.json()["error"] == "APPROVAL_MISSING"

    r = client.post(f"/api/incidents/{inc}/approvals", headers=SRE,
                    json={"action_id": shed["id"], "decision": "approve", "rationale": "drain the ledger queue"})
    assert r.status_code == 200
    r = client.post(f"/api/incidents/{inc}/actions", headers=AGENT, json=body)
    assert r.status_code == 200 and r.json()["outcome"] == "applied", r.text

    r = client.post(f"/api/incidents/{inc}/verification", headers=AGENT)
    v = r.json()["verification"]
    assert v["cause_removed"] and v["symptom_resolved"] and v["recovered"], r.json()["windows"]
    assert "removed earlier by " + revert.sha in v["note"]
    assert all("load shedding is on" in w["reason"] for w in r.json()["windows"])
    assert len(events(client, inc, "plan_proposed")) == 1, "no loop: one plan, one step"


def test_M_without_load_shedding_verification_says_cause_removed_symptom_persists(env):
    _, services = env
    _, ctx = open_storm(services)
    cause = ctx["cause"]
    ref = f"{cause.object_kind}/{cause.object_name}"
    cluster = SimpleNamespace(current=lambda r, f: cause.previous, controller_state=lambda r: None)
    probe = SimTelemetryProbe(FIXTURES)
    fields = [(ref, cause.field, cause.previous)]

    storm = probe.window(ctx["info"], cluster, 1, None, False, False, fields=fields)
    assert storm["mode"] == "storm" and storm["reason"].startswith("cause removed, symptom persists")
    assert storm["error_rate_after"] > 0.01, "the upstream keeps failing after the revert"

    shed = probe.window(ctx["info"], cluster, 1, None, False, True, fields=fields)
    assert shed["mode"] == "recovered" and shed["error_rate_after"] < storm["error_rate_after"]


def test_a_failed_verification_with_the_cause_removed_makes_the_next_plan_shed_load(env):
    """Part I: our own revert removed the cause but the symptom stayed -> the next plan sheds load."""
    client, services = env
    inc = open_attributed(services, "A")
    plan = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    act = primary(plan)
    if act["approval_state"] == "pending":
        client.post(f"/api/incidents/{inc}/approvals", headers=SRE,
                    json={"action_id": act["id"], "decision": "approve", "rationale": "revert"})
    body = {"plan_id": plan["id"], "action_id": act["id"], "idempotency_key": "a-rb-1", "dry_run": False}
    assert client.post(f"/api/incidents/{inc}/actions", headers=AGENT, json=body).json()["outcome"] == "applied"

    # what the verifier records when the revert held but retries kept the upstream overloaded
    command = deps.incident_command()
    command.transition(inc, Status.PLANNING, "verification failed: cause removed, symptom persists", "auto-agent",
                       "agent", extra_events=[(E.VERIFICATION_FAILED, {"verification": {
                           "cause_removed": True, "symptom_resolved": False,
                           "note": "cause removed, symptom persists: retries keep the upstream overloaded"}})])

    again = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    assert primary(again)["kind"] == "load_shed"
    assert again["ladder"]["basis"]["state"] == "cause_removed_symptom_persists"
    assert "roll_back" not in [a["kind"] for a in again["actions"]]
