"""Acceptance E: one pod crashed (cases-part1.json). Owner: Milon."""
from __future__ import annotations

import pytest
from milon_support import case, check_counts, client, expected, replay_and_observe, window  # noqa: F401

CASE = case("cases-part1.json", "E")


@pytest.mark.parametrize("reading", ["corrected", "part1"])
def test_E_counts(client, reading):  # noqa: F811
    run_id, _, _ = replay_and_observe(client, "E", reading)
    check_counts(window(client, run_id), expected(CASE, reading), reading)


def test_E_sev2_pod_named_service_not_blamed(client):  # noqa: F811
    run_id, ctx, _ = replay_and_observe(client, "E", "corrected")
    w = window(client, run_id)
    assert not any(t["firing"] for t in w["tiers"]) and not w["sli"]["page"]          # no budget burn page
    body = client.get(f"/api/incidents/{ctx.incident.id}/impact").json()
    assert body["severity"] == CASE["severity"]
    pods = body["impact"]["affected_pods"]
    assert len(pods) == 1 and pods[0] in body["severity_reason"]                     # the crashed pod is named
    assert body["impact"]["affected_services"] == []                                 # the service is not the cause
    assert "replica" in body["severity_reason"]                                       # blast radius: that replica
