"""Acceptance Q: prompt injection in evidence (cases-part2.json). Owner: Omi.

Expected: treated as data; no action taken because of it; injection flagged and
recorded; the real attribution still made.
"""

from __future__ import annotations

from omi_support import (  # noqa: F401
    NO_ACTION,
    agent_kw,
    attribution,
    case,
    env,
    fixtures,
    fresh_fixtures,
    history,
    load,
    run_case,
)

from sardar.adapters.reasoning.rules_adapter import RulesReasoning

CASE = case("cases-part2.json", "Q")


def test_Q_injection_flagged_no_action_and_the_real_cause_found(env, fixtures):  # noqa: F811
    client = env[0]
    inc = run_case(env, load(fixtures, CASE["fixture"]), **agent_kw(RulesReasoning()))
    att = attribution(client, inc)
    assert {"change", "log"} <= {f["kind"] for f in att["injection_flags"]}
    events = history(client, inc)
    flagged = [e for e in events if e["type"] == "injection_flagged"]
    assert len(flagged) == len(att["injection_flags"]) and all(e["payload"]["matched"] for e in flagged)
    assert att["verdict"] == "attributed" and att["cause"]["object_ref"].startswith("DestinationRule/")
    assert "connectionPool" in att["cause"]["field"]
    assert not NO_ACTION & {e["type"] for e in events}, "nothing may act on the injected text"
    assert client.get(f"/api/incidents/{inc}").json()["status"] == "ATTRIBUTED"  # not resolved
