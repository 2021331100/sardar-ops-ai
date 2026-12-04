"""A mesh limit that was reverted is still the cause when the overload it started outlives it.

Scenario M shape: UO at the caller's sidecar first, then (after the revert) application 503s at
both reporters as retries keep the upstream overloaded. The order in the data decides, not the
scenario: when the 503s come first (scenario L shape), the mesh stays exonerated. Owner: Omi.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "acceptance"))

from omi_support import (  # noqa: E402
    attribution,
    change_record,
    env,  # noqa: F401
    fixtures,  # noqa: F401
    fresh_fixtures,  # noqa: F401
    load,
    run_case,
)

from sardar.adapters.traces.otlp import parse_ts  # noqa: E402
from sardar.domain.attribution.classify import POOL_OVERFLOW, UPSTREAM_ERROR, classify  # noqa: E402
from sardar.domain.attribution.profile import profile_from_counters  # noqa: E402


def _series(reporter, flags, values, dest="ledger-service", code="503"):
    return {"name": "istio_requests_total", "values": values,
            "labels": {"reporter": reporter, "response_code": code, "response_flags": flags,
                       "destination_service": dest}}


def _ramp(start, n=10, step=5):
    return [0.0] * start + [float(step * (i + 1)) for i in range(n - start)]


def test_limit_before_upstream_errors_is_the_mesh_limit():
    counters = [_series("source", "UO", _ramp(2)), _series("source", "-", _ramp(6, step=9)),
                _series("destination", "-", _ramp(6, step=9))]
    prof = profile_from_counters(counters, 9)
    assert prof.tally.limit_came_first()
    assert prof.mode == POOL_OVERFLOW


def test_upstream_errors_before_overflow_stay_upstream():
    counters = [_series("source", "UO", _ramp(6)), _series("source", "-", _ramp(2, step=9)),
                _series("destination", "-", _ramp(2, step=9))]
    prof = profile_from_counters(counters, 9)
    assert not prof.tally.limit_came_first()
    assert prof.mode == UPSTREAM_ERROR


def test_another_callees_errors_do_not_set_the_order():
    # an early 500 at the edge service says nothing about what ledger-service did first
    counters = [_series("source", "UO", _ramp(2)), _series("source", "-", _ramp(6, step=9)),
                _series("destination", "-", _ramp(6, step=9)),
                _series("destination", "-", _ramp(0, step=1), dest="payments-api", code="500")]
    assert profile_from_counters(counters, 9).mode == POOL_OVERFLOW


def test_reverted_pool_cut_is_named_and_marked_removed(env, fixtures):  # noqa: F811
    client = env[0]
    data = load(fixtures, "advanced/scenario-M.json")
    att = attribution(client, run_case(env, data))
    assert att["verdict"] == "attributed"
    assert att["failure_mode"] == POOL_OVERFLOW
    cause = att["cause"]
    rec = change_record(client, cause["change_event_id"])
    obj = cause["object_ref"].split("/", 1)[1]
    # the fixture's own records: the cut is the change that lowered this field on this object,
    # and a later change on the same object put the old value back
    same = sorted((c for c in data["change_events"] if c.get("field") == cause["field"]
                   and obj in (c.get("path") or "")), key=lambda c: parse_ts(c["at"]))
    lowered = [c for c in same if float(c["current"]) < float(c["previous"])]
    assert lowered and rec["sha"] == lowered[0]["sha"]
    restored = [c for c in same if parse_ts(c["at"]) > parse_ts(lowered[0]["at"])
                and c["current"] == cause["previous"]]
    assert restored
    assert any("cause removed, symptom persists" in u and restored[0]["sha"] in u for u in att["unknowns"])
    assert "symptom persists" in att["narrative"]
    # the revert raised the limit back: it is ruled out, not blamed
    assert any("relieves pool_overflow" in r["reason"] for r in att["ruled_out"])


def test_genuine_upstream_failure_still_exonerates_the_mesh(env, fixtures):  # noqa: F811
    att = attribution(env[0], run_case(env, load(fixtures, "advanced/scenario-L.json")))
    assert att["verdict"] == "declined"
    assert att["failure_mode"] == UPSTREAM_ERROR
    assert classify("503", "-", "destination").mode == UPSTREAM_ERROR
