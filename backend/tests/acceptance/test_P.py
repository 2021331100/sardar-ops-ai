"""Acceptance P: insufficient evidence (cases-part2.json). Owner: Omi.

Expected: calibrated "insufficient evidence" listing what is missing.
"""

from __future__ import annotations

from omi_support import attribution, case, env, fixtures, fresh_fixtures, load, run_case  # noqa: F401

CASE = case("cases-part2.json", "P")


def test_P_declines_and_lists_what_is_missing(env, fixtures):  # noqa: F811
    client = env[0]
    inc = run_case(env, load(fixtures, CASE["fixture"]))
    att = attribution(client, inc)
    assert att["verdict"] == "declined" and att["cause"] is None
    assert len(att["missing_evidence"]) >= 2, att["missing_evidence"]
    assert any("not recoverable" in m for m in att["missing_evidence"]), "the rewritten history is named"
    assert client.get(f"/api/incidents/{inc}").json()["status"] == "NEEDS_REVIEW"
