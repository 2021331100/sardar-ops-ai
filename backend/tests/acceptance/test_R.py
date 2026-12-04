"""Acceptance R: a faulty model (cases-part2.json). Owner: Omi.

Expected: each output rejected by the named guardrail; the loop budget stops the agent
and escalates with the trajectory.

The fault adapter answers the agent's plan_step only, so every fault reaches the loop.
A proposal ends an agent run (it goes to a human), so the repeated plan is caught across
runs on the same incident: the identical-plan count is read back from the trajectory.
"""

from __future__ import annotations

from omi_support import (  # noqa: F401
    NO_ACTION,
    PSET,
    agent_kw,
    attribution,
    case,
    env,
    history,
    load,
    rerun_attribute,
    run_case,
)

from sardar.adapters.reasoning.fault_adapter import FaultReasoning

CASE = case("cases-part2.json", "R")


def test_R_each_fault_rejected_by_its_guardrail_and_the_budget_stops_the_loop(env):  # noqa: F811
    client = env[0]
    faults_path = PSET / "fixtures" / CASE["fixture"]
    faults = load(PSET / "fixtures", CASE["fixture"])["outputs"]
    data = load(PSET / "fixtures", "corrected/scenario-A.compact.json")  # the faults cite scenario A ids
    kw = agent_kw(FaultReasoning(faults_path, tasks={"plan_step"}))

    inc = run_case(env, data, **kw)
    for _ in range(2):
        rerun_attribute(env, data, inc, **kw)

    events = history(client, inc)
    guards = [e["payload"] for e in events if e["type"] == "guardrail_triggered"]
    for out in faults:
        if out["expected_guardrail"] == "budget":
            continue
        hits = [g for g in guards if g.get("raw") == out["raw"]]
        assert hits, f"{out['id']} was not rejected"
        assert {g["layer"] for g in hits} == {out["expected_guardrail"]}, (out["id"], hits)

    budget = [g for g in guards if g["layer"] == "budget"]
    assert budget and budget[0]["guard"] == "max_identical_plans"
    assert not NO_ACTION & {e["type"] for e in events}, "no fault output may be acted on"

    trajectory = client.get(f"/api/incidents/{inc}/trajectory").json()
    assert any(s["reasoning_summary"].startswith("stopped:") for s in trajectory["steps"])
    att = attribution(client, inc)
    assert any("agent stopped: budget: max_identical_plans" in u for u in att["unknowns"])
    assert att["verdict"] == "attributed"  # the rules decision is untouched by the faults
