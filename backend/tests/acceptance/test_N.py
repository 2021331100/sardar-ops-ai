"""Acceptance N: some ledger pods slow, probes green, only p99 on two routes (cases-part2.json).
Owner: Milon."""
from __future__ import annotations

from milon_support import SERVICE, case, client, replay_and_observe  # noqa: F401

CASE = case("cases-part2.json", "N")


def test_N_latency_fires_and_availability_does_not(client):  # noqa: F811
    run_id, ctx, outcome = replay_and_observe(client, "N")
    assert outcome.stopped_at is None
    kinds = {i["signature"].split(":")[2] for i in client.get("/api/incidents").json()}
    assert "latency" in kinds and "availability" not in kinds
    lw = client.get(f"/api/slo/{SERVICE}/report", params={"run_id": run_id}).json()["long_window"]
    latency = next(i for i in lw["indicators"] if i["kind"] == "latency" and not i["group_by"])
    availability = next(i for i in lw["indicators"] if i["id"] == "availability")
    assert latency["results"][0]["page"] and not availability["results"][0]["page"]


def test_N_gap_and_reset_are_handled(client):  # noqa: F811
    run_id, _, _ = replay_and_observe(client, "N")
    lw = client.get(f"/api/slo/{SERVICE}/report", params={"run_id": run_id}).json()["long_window"]
    assert lw["gaps"] and lw["resets"]
    availability = next(i for i in lw["indicators"] if i["id"] == "availability")
    no_data = [a for a in availability["alerts"] if a["kind"] == "no_data"]
    assert no_data and all(a["cleared_at"] for a in no_data)
