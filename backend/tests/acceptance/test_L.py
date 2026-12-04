"""Acceptance L: cause outside the mesh (cases-part2.json). Owner: Omi.

Expected: mesh config exonerated; upstream dependency named.
"""

from __future__ import annotations

import re

from omi_support import RUN, attribution, case, env, fixtures, fresh_fixtures, load, run_case  # noqa: F401

CASE = case("cases-part2.json", "L")


def test_L_mesh_exonerated_and_the_dependency_named(env, fixtures):  # noqa: F811
    client = env[0]
    att = attribution(client, run_case(env, load(fixtures, CASE["fixture"])))
    assert att["verdict"] != "attributed" and att["cause"] is None
    assert not any(c["object_ref"].startswith("DestinationRule/") for c in att["candidates"])
    mesh = [r for r in att["ruled_out"] if "DestinationRule/" in r["description"]]
    assert mesh and all("exonerated" in r["reason"] for r in mesh)
    named = [m for m in att["missing_evidence"] if "names an upstream dependency" in m]
    assert named, att["missing_evidence"]
    log_id = re.search(r"log (\S+) names", named[0]).group(1)
    r = client.get(f"/api/evidence/log/{log_id}", params={"run_id": RUN})
    assert r.status_code == 200 and r.json()["record"]["message"].split(":")[0] in named[0]
