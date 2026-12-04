"""Acceptance B: canary is failing (cases-part1.json). Owner: Milon."""
from __future__ import annotations

import pytest
from milon_support import case, check_counts, client, expected, replay_and_observe, window  # noqa: F401

CASE = case("cases-part1.json", "B")


@pytest.mark.parametrize("reading", ["corrected", "part1"])
def test_B_counts(client, reading):  # noqa: F811
    run_id, _, _ = replay_and_observe(client, "B", reading)
    check_counts(window(client, run_id), expected(CASE, reading), reading)


def test_B_spike_is_the_canary_not_the_service(client):  # noqa: F811
    run_id, ctx, _ = replay_and_observe(client, "B", "corrected")
    w = window(client, run_id)
    assert not w["sli"]["page"] and not any(t["firing"] for t in w["tiers"])     # below the page threshold
    assert ctx.anomaly.kind == "canary"
    inc = client.get(f"/api/incidents/{ctx.incident.id}").json()
    assert inc["severity"] == "SEV-2" and "canary" in inc["severity_reason"]
    canary = next(e for e in w["exclusions"] if e["rule_id"] == "canary-route")
    assert abs(canary["sli_without_rule"] - w["sli"]["sli"]) > 0.1                # the spike sits in the canary


def test_B_part1_stays_below_every_page_threshold(client):  # noqa: F811
    run_id, ctx, _ = replay_and_observe(client, "B", "part1")
    w = window(client, run_id)
    tier1, *slower = w["tiers"]
    assert not tier1["firing"] and tier1["short_burn"] < tier1["threshold"]
    # 7x over 5 minutes says nothing about 30m or longer: those tiers read prior_clean
    assert slower and not any(t["firing"] for t in slower)
    assert not w["sli"]["page"]
    inc = client.get(f"/api/incidents/{ctx.incident.id}").json()
    assert inc["severity"] == "SEV-2" and "canary" in inc["severity_reason"]
