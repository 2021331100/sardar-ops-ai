"""R8 on the Part II fixtures: 72 h counters, all tiers, resets, gaps, latency, merchant,
low-traffic guard, occurrences vs timeslices, export. Nothing here names a record ID or a
point index: expectations are derived from the counters themselves."""
from __future__ import annotations

import copy
from datetime import UTC, datetime

import pytest
import yaml
from conftest import FIXTURES

from sardar.adapters.ingest.fixture_loader import FixtureLoader
from sardar.domain.slo.config import SloConfigError, parse_slo_config
from sardar.domain.slo.counters import CounterSeries, Timeline, increases, scan_counters
from sardar.domain.slo.export import openslo, prometheus_rules
from sardar.domain.slo.longrun import LongEvaluator, parse_long_slis

LATENCY_FAULTS = ("scenario-N.json", "variants/latency-queueing.json", "variants/outlier-partial.json")
NO_LATENCY_FAULT = ("scenario-I.json", "scenario-J.json", "scenario-K.json", "scenario-M.json",
                    "scenario-O.json", "scenario-P.json", "scenario-Q.json", "variants/outlier-full.json")


@pytest.fixture(scope="module")
def specs(slo_raw):
    return {s.id: s for s in parse_long_slis(slo_raw["long_window"])}


def _load(file, root=FIXTURES):
    return FixtureLoader(root).load_counters(f"advanced/{file}")


def _ev(file, spec, slo_config, root=FIXTURES):
    timeline, series, _ = _load(file, root)
    return LongEvaluator(series, timeline, spec, slo_config.ladder)


# ---------- counter arithmetic ----------

def test_reset_counts_the_new_value_not_a_negative_increase():
    inc = increases([10, 20, 5, 9])
    assert inc.deltas == (None, 10.0, 5.0, 4.0) and inc.resets == (2,)


def test_gap_is_not_zero_and_the_next_point_carries_the_increase():
    inc = increases([10, None, None, 40])
    assert inc.deltas == (None, None, None, 30.0) and inc.gaps == ((1, 2),)


def test_fixture_reset_and_gap_are_found_without_knowing_where():
    _, series, _ = _load("scenario-N.json")
    health = scan_counters(series)
    assert any(h.resets for h in health), "the fixture's counter reset was not detected"
    assert any(h.gaps for h in health), "the fixture's scrape gap was not detected"
    for s in series:
        assert all(d is None or d >= 0 for d in increases(s.values).deltas)


# ---------- indicators ----------

@pytest.mark.parametrize("file", LATENCY_FAULTS)
def test_latency_pages_and_availability_does_not(file, specs, slo_config):
    lat = _ev(file, specs["latency-300ms"], slo_config).at()[0]
    avail = _ev(file, specs["availability"], slo_config).at()[0]
    assert lat.page and lat.firing_tiers[0].tier == 1
    assert not avail.page


@pytest.mark.parametrize("file", NO_LATENCY_FAULT)
def test_no_false_latency_page(file, specs, slo_config):
    assert not _ev(file, specs["latency-300ms"], slo_config).at()[0].page


def _first_increase(series: list[CounterSeries], **labels) -> int | None:
    for s in series:
        if all(s.labels.get(k) == v for k, v in labels.items()):
            for i, d in enumerate(increases(s.values).deltas):
                if d:
                    return i
    return None


def test_queueing_shows_on_latency_before_the_first_503(specs, slo_config):
    timeline, series, _ = _load("variants/latency-queueing.json")
    first_uo = _first_increase(series, response_flags="UO")
    ev = LongEvaluator(series, timeline, specs["latency-300ms"], slo_config.ladder)
    first_latency_page = ev.first_page()
    assert first_uo is not None and first_latency_page is not None
    assert first_latency_page < first_uo


def test_merchant_fails_inside_a_healthy_aggregate(specs, slo_config):
    merchants = _ev("scenario-N.json", specs["merchant"], slo_config).at()
    failing = [m for m in merchants if m.page]
    assert failing and all(m.group for m in failing)
    assert not _ev("scenario-N.json", specs["availability"], slo_config).at()[0].page


def test_low_traffic_route_never_pages(specs, slo_config):
    for file in ("scenario-I.json", "scenario-N.json"):
        routes = _ev(file, specs["route"], slo_config).at()
        assert routes, "no per-route series found"
        for r in routes:
            assert not r.page
            assert any("insufficient traffic" in n for n in r.notes)


def test_no_data_alert_fires_during_gap_and_clears(specs, slo_config):
    ev = _ev("scenario-N.json", specs["availability"], slo_config)
    alerts = [a for a in ev.alert_timeline() if a[0] == "no_data"]
    assert alerts and all(cleared is not None and cleared > fired for _, fired, cleared in alerts)
    fired = alerts[0][1]
    assert fired > 0                                   # the first point is warm-up, not a gap
    during = ev.at(fired)[0]
    assert during.no_data is not None and not during.page


def test_occurrences_and_timeslices_side_by_side(specs, slo_config):
    r = _ev("scenario-N.json", specs["latency-300ms"], slo_config).at()[0]
    assert set(r.views) == {"occurrences", "timeslices"}
    occ, ts = r.views["occurrences"], r.views["timeslices"]
    assert occ.total > 100_000 and ts.total <= 4320        # requests vs minutes
    assert 0 < occ.sli < 1 and 0 < ts.sli < 1


def test_objective_change_recomputes_from_the_same_counters(slo_raw, slo_config):
    raw = copy.deepcopy(slo_raw)
    for s in raw["long_window"]["slis"]:
        if s["id"] == "merchant":
            s["objective"] = 0.5
            s["budgeting_method"] = "timeslices"
    loose = {s.id: s for s in parse_long_slis(raw["long_window"])}["merchant"]
    timeline, series, _ = _load("scenario-N.json")
    r = LongEvaluator(series, timeline, loose, slo_config.ladder).at()[0]
    assert r.method == "timeslices" and r.objective == 0.5


@pytest.mark.slow
def test_r8_behaviour_holds_for_another_seed(seed7_root, specs, slo_config):
    for file in LATENCY_FAULTS:
        assert _ev(file, specs["latency-300ms"], slo_config, seed7_root).at()[0].page
    for file in NO_LATENCY_FAULT:
        assert not _ev(file, specs["latency-300ms"], slo_config, seed7_root).at()[0].page
    assert any(m.page for m in _ev("scenario-N.json", specs["merchant"], slo_config, seed7_root).at())


# ---------- export and config ----------

def test_prometheus_rules_are_valid_yaml_with_every_tier(specs, slo_config):
    text = prometheus_rules(list(specs.values()), slo_config.ladder, "payments-api")
    doc = yaml.safe_load(text)
    for group in doc["groups"]:
        alerts = [r for r in group["rules"] if "alert" in r]
        assert len(alerts) == len(slo_config.ladder) + 1          # every tier + no-data
    exprs = " ".join(r["expr"] for g in doc["groups"] for r in g["rules"])
    assert 'pod=""' in exprs and 'response_code=~"5.."' in exprs and "by (merchant)" in exprs


def test_openslo_documents(specs):
    docs = [d for d in yaml.safe_load_all(openslo(list(specs.values()), "payments-api")) if d]
    assert len(docs) == len(specs)
    lat = next(d for d in docs if d["metadata"]["name"].endswith("latency-300ms"))
    assert lat["spec"]["budgetingMethod"] == "Timeslices"
    assert lat["spec"]["objectives"][0]["timeSliceTarget"] == 0.9


def test_latency_spec_needs_a_threshold():
    with pytest.raises(SloConfigError, match="threshold_le"):
        parse_long_slis({"slis": [{"id": "x", "kind": "latency", "metric": "m", "objective": 0.99}]})


def test_slo_config_still_parses(slo_raw):
    assert parse_slo_config(slo_raw).ladder


def test_timeline_points_are_end_of_minute():
    t = Timeline(datetime(2026, 11, 29, 20, 5, tzinfo=UTC), 60, 4320)
    assert t.time_of(4319) == datetime(2026, 12, 2, 20, 5, tzinfo=UTC)   # = window end
