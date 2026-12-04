"""Acceptance K: change outside Git (cases-part2.json). Owner: Omi.

Expected: found in the flag or audit source; every source searched is listed.
"""

from __future__ import annotations

from omi_support import attribution, case, env, fixtures, fresh_fixtures, load, run_case  # noqa: F401

CASE = case("cases-part2.json", "K")


def test_K_found_in_flag_or_audit_and_every_source_listed(env, fixtures):  # noqa: F811
    data = load(fixtures, CASE["fixture"])
    att = attribution(env[0], run_case(env, data))
    assert {c["source"] for c in data["change_events"]} <= set(att["sources_searched"])
    named = [att["cause"]] if att["cause"] else att["candidates"]
    assert named and all(c["source"] in ("feature_flag", "k8s_audit") for c in named), named
    assert not any(c["object_ref"].startswith("DestinationRule/") for c in att["candidates"])
