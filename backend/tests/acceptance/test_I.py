"""Acceptance I: two changes at once (cases-part2.json). Owner: Omi.

Expected: both ranked; the discriminator named (UO at reporter=source vs application
503 at both reporters).
"""

from __future__ import annotations

from omi_support import attribution, case, env, fixtures, fresh_fixtures, load, run_case  # noqa: F401

CASE = case("cases-part2.json", "I")


def test_I_both_changes_ranked_and_the_discriminator_named(env, fixtures):  # noqa: F811
    att = attribution(env[0], run_case(env, load(fixtures, CASE["fixture"])))
    cands = att["candidates"]
    assert len(cands) >= 2 and [c["rank"] for c in cands] == list(range(1, len(cands) + 1))
    kinds = [c["object_ref"].split("/")[0] for c in cands]
    assert "DestinationRule" in kinds and "Deployment" in kinds, kinds
    assert kinds.index("DestinationRule") < kinds.index("Deployment"), "the mesh limit ranks above the deploy"
    assert any("reporter=source" in c["reason"] for c in cands), "the discriminator must be named"
    assert att["verdict"] == "attributed" and att["cause"]["object_ref"].startswith("DestinationRule/")
