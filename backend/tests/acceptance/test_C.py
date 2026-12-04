"""Acceptance C: the mesh is shedding (cases-part1.json). Owner: Milon."""
from __future__ import annotations

import pytest
from milon_support import case, check_counts, client, expected, replay_and_observe, window  # noqa: F401

CASE = case("cases-part1.json", "C")


@pytest.mark.parametrize("reading", ["corrected", "part1"])
def test_C_counts(client, reading):  # noqa: F811
    run_id, _, _ = replay_and_observe(client, "C", reading)
    check_counts(window(client, run_id), expected(CASE, reading), reading)


def test_C_shed_rate_shown_separately(client):  # noqa: F811
    run_id, _, _ = replay_and_observe(client, "C", "corrected")
    w = window(client, run_id)
    shed = next(e for e in w["exclusions"] if e["rule_id"] == "mesh-local-rate-limit")
    assert shed["removed"] > 0 and "mesh_rejected" in shed["explanation"]
    shed_rate = shed["removed"] / w["sli"]["raw_total"]
    assert shed_rate > w["sli"]["error_rate"]                       # shed share differs from the user-visible rate
    assert shed["sli_without_rule"] < w["sli"]["sli"]
