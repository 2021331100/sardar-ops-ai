"""Acceptance A: connection pool collapsed (cases-part1.json). Owner: Omi."""

from __future__ import annotations

import pytest
from omi_support import (  # noqa: F401
    assert_every_reference_opens,
    attribution,
    case,
    change_record,
    env,
    fixtures,
    fresh_fixtures,
    load,
    run_case,
)

CASE = case("cases-part1.json", "A")


@pytest.mark.parametrize("reading", ["corrected", "part1"])
def test_A_cause_is_the_object_field_values_and_commit(env, fixtures, reading):  # noqa: F811
    client = env[0]
    rel = ("corrected/" if reading == "corrected" else "") + CASE["fixture"]
    inc = run_case(env, load(fixtures, rel))
    att = attribution(client, inc)
    exp = CASE["attribution"]
    cause = att["cause"]
    assert att["verdict"] == "attributed", att["missing_evidence"]
    assert (cause["object_ref"], cause["field"]) == (exp["object"], exp["field"])
    assert (cause["previous"], cause["current"]) == (exp["previous_value"], exp["current_value"])
    assert change_record(client, cause["change_event_id"])["sha"] == exp["change_event"]
    assert {"metric", "log", "span"} <= {e["kind"] for e in cause["evidence"]}
    assert att["ruled_out"], "at least one alternative must be ruled out"
    assert att["review_state"] == "unconfirmed"  # a human confirms (L1)
    assert_every_reference_opens(client, att)
    assert client.get(f"/api/incidents/{inc}").json()["status"] == "ATTRIBUTED"
