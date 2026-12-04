"""Acceptance D: retries amplified it (cases-part1.json). Owner: Milon."""
from __future__ import annotations

import pytest
from milon_support import case, check_counts, client, expected, replay_and_observe, window  # noqa: F401

CASE = case("cases-part1.json", "D")


@pytest.mark.parametrize("reading", ["corrected", "part1"])
def test_D_counts(client, reading):  # noqa: F811
    run_id, _, _ = replay_and_observe(client, "D", reading)
    check_counts(window(client, run_id), expected(CASE, reading), reading)


@pytest.mark.parametrize("reading", ["corrected", "part1"])
def test_D_amplification_with_its_counters(client, reading):  # noqa: F811
    _, ctx, _ = replay_and_observe(client, "D", reading)
    imp = client.get(f"/api/incidents/{ctx.incident.id}/impact").json()["impact"]
    counters = imp["amplification_counters"]
    for name, value in CASE["metrics"].items():
        assert counters[name] == value
    corrected = CASE["corrected"]
    assert imp["amplification"] == pytest.approx(corrected["attempts_per_failed_request"])
    # every other reading is reproducible from the counters shown next to it
    load = counters["upstream_rq_total"] / (counters["upstream_rq_total"] - counters["upstream_rq_retry"])
    assert load == pytest.approx(corrected["load_amplification"], abs=0.01)
    failed_attempt_rate = counters["failed_attempts"] / counters["attempts"]
    assert failed_attempt_rate == pytest.approx(corrected["failed_attempt_rate"], abs=0.001)
    part1 = CASE["part1"]
    assert counters["failed_attempts"] / counters["user_requests"] == pytest.approx(part1["internal_error_rate"])
    assert part1["internal_error_rate"] / imp["user_visible_rate"] == pytest.approx(part1["amplification_factor"])
    assert imp["evidence"]


def test_D_budget_charged_on_user_visible_only(client):  # noqa: F811
    run_id, ctx, _ = replay_and_observe(client, "D", "corrected")
    w = window(client, run_id)
    assert w["budget"]["consumed"] == CASE["user_visible"]["errors"]
    budgets = client.get("/api/budgets").json()["incidents"]
    assert next(b for b in budgets if b["incident_id"] == ctx.incident.id)["budget_consumed"] == w["budget"]["consumed"]
