"""Post-remediation telemetry: the behaviour follows the cluster state and the fixture's
context facts, never the scenario letter. Scenarios are picked by the facts they carry."""
from __future__ import annotations

import dataclasses
from datetime import timedelta
from types import SimpleNamespace

import pytest
from conftest import FIXTURES

from sardar.adapters.ingest.fixture_loader import FixtureLoader
from sardar.adapters.metrics.sim_telemetry import (
    ClusterSnapshot,
    SimTelemetry,
    faulty_fields,
    parse_sim_settings,
    simulate_window,
)


def _scenarios(root=FIXTURES):
    loader = FixtureLoader(root)
    return [loader.load(s.id) for s in loader.list_scenarios() if s.part == "I"]


def _with(pred, root=FIXTURES):
    found = [s for s in _scenarios(root) if pred(s)]
    if not found:
        pytest.skip("no scenario carries this fact")
    return found[0]


def _restored(sc, **kw):
    ff = faulty_fields(sc)
    return ClusterSnapshot(values={(f.object_ref, f.field): f.good_value for f in ff},
                           now=sc.window_end, applied_at=sc.window_end + timedelta(seconds=5), **kw)


def _untouched(sc):
    return ClusterSnapshot(values={(f.object_ref, f.field): f.bad_value for f in faulty_fields(sc)},
                           now=sc.window_end)


def _plain(sc):
    c = sc.context
    return faulty_fields(sc) and not c.get("remediation_attempt") and not c.get("controllers")


def test_restoring_the_faulty_fields_returns_to_baseline():
    sc = _with(lambda s: _plain(s) and not s.context.get("retry_policy"))
    w = simulate_window(sc, "RUN-T", _restored(sc))
    assert w.mode == "recovered"
    assert w.error_rate_before > 0.01 and w.error_rate_after < 0.005


def test_untouched_cluster_keeps_failing():
    sc = _with(_plain)
    w = simulate_window(sc, "RUN-T", _untouched(sc))
    assert w.mode == "unchanged" and w.error_rate_after > 0.5 * w.error_rate_before


def test_restoring_a_value_already_recorded_as_broken_is_fully_down():
    sc = _with(lambda s: (s.context.get("remediation_attempt") or {}).get("applied_value") is not None)
    w = simulate_window(sc, "RUN-T", _restored(sc))
    assert w.mode == "down" and w.error_rate_after > 0.99
    assert "already tried" in w.reason


def test_out_of_band_fix_under_self_heal_flaps():
    sc = _with(lambda s: any(c.get("self_heal") for c in s.context.get("controllers") or []))
    ctl = next(c for c in sc.context["controllers"] if c.get("self_heal"))
    w = simulate_window(sc, "RUN-T", _restored(sc, controller=ctl))
    assert w.mode == "flapping" and w.revert_at is not None
    rows = [r for r in w.observations if r["attempt_number"] == 1 and not r["is_canary"] and not r["mesh_rejected"]]
    before = [r for r in rows if r["ts"] < w.revert_at]
    after = [r for r in rows if r["ts"] >= w.revert_at]

    def bad(xs):
        return sum(r["outcome"] != "success" for r in xs) / len(xs)

    assert bad(before) < 0.01 and bad(after) > 0.05

    via_git = simulate_window(sc, "RUN-T", _restored(sc, controller=ctl, applied_out_of_band=False))
    assert via_git.mode == "recovered"
    in_window = simulate_window(sc, "RUN-T", _restored(sc, controller={**ctl, "sync_window_active": True}))
    assert in_window.mode == "recovered"


def test_retry_storm_persists_until_load_is_shed():
    sc = _with(lambda s: _plain(s) and not s.context.get("retry_policy"))
    stormy = dataclasses.replace(sc, context={**sc.context, "retry_policy": {"attempts": 3, "retry_on": "5xx"}})
    w = simulate_window(stormy, "RUN-T", _restored(stormy))
    assert w.mode == "storm" and w.error_rate_after > 0.05
    assert any(r["attempt_number"] > 1 for r in w.observations)
    shed = simulate_window(stormy, "RUN-T", _restored(stormy, load_shed=True))
    assert shed.mode == "recovered"


def test_same_run_and_window_replays_identically_and_next_window_differs():
    sc = _with(_plain)
    a = simulate_window(sc, "RUN-T", _restored(sc))
    b = simulate_window(sc, "RUN-T", _restored(sc))
    c = simulate_window(sc, "RUN-T", dataclasses.replace(_restored(sc), window_index=2))
    assert a.observations == b.observations and a.observations != c.observations


def test_rows_carry_request_observation_fields_and_window_length():
    sc = _with(_plain)
    w = simulate_window(sc, "RUN-T", _restored(sc))
    keys = {"id", "run_id", "ts", "route", "service", "outcome", "attempt_number",
            "is_canary", "mesh_rejected", "latency_ms"}
    assert all(set(r) == keys for r in w.observations)
    assert w.end - w.start == sc.window_end - sc.window_start
    assert all(w.start <= r["ts"] < w.end for r in w.observations)


def test_adapter_next_window_uses_the_run():
    loader = FixtureLoader(FIXTURES)
    sc = _with(_plain)
    sim = SimTelemetry(loader.load, parse_sim_settings({"baseline_error_rate": 0.0}))
    run = SimpleNamespace(id="RUN-X", scenario=sc.scenario, reading="corrected")
    rows = sim.next_window(run, _restored(sc))
    assert rows and sim.last.mode == "recovered" and sim.last.error_rate_after == 0.0
    assert all(r["run_id"] == "RUN-X" for r in rows)


@pytest.mark.slow
def test_behaviour_holds_for_another_seed(seed7_root):
    for sc in _scenarios(seed7_root):
        if not faulty_fields(sc):
            continue
        assert simulate_window(sc, "RUN-S", _untouched(sc)).mode == "unchanged"
        w = simulate_window(sc, "RUN-S", _restored(sc))
        if (sc.context.get("remediation_attempt") or {}).get("applied_value") is not None:
            assert w.mode == "down"
        elif _plain(sc) and not sc.context.get("retry_policy"):
            assert w.mode == "recovered"
