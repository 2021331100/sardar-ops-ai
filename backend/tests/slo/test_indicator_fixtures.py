"""R1 numbers for A-E, counted from the fixtures (never hard-coded per record)."""
from __future__ import annotations

import copy

import pytest
from conftest import FIXTURES, MAKE_FIXTURES, load_run
from sardar.adapters.ingest.fixture_loader import generate_fixtures
from sardar.domain.slo.config import parse_slo_config
from sardar.domain.slo.evaluate import evaluate_requests

SERVICE = "payments-api"

# (scenario, reading) -> (excluded per rule, user-visible errors, user-visible total, burn)
EXPECTED = {
    ("A", "corrected"): ({"canary-route": 0, "mesh-local-rate-limit": 0, "retried-attempt": 0}, 4260, 30000, 142),
    ("A", "part1"):     ({"canary-route": 0, "mesh-local-rate-limit": 0, "retried-attempt": 0}, 4260, 30000, 142),
    ("B", "corrected"): ({"canary-route": 4242, "mesh-local-rate-limit": 0, "retried-attempt": 0}, 18, 25758, 0.7),
    ("B", "part1"):     ({"canary-route": 4080, "mesh-local-rate-limit": 0, "retried-attempt": 0}, 181, 25920, 7),
    ("C", "corrected"): ({"canary-route": 0, "mesh-local-rate-limit": 9000, "retried-attempt": 0}, 105, 21000, 5),
    ("C", "part1"):     ({"canary-route": 0, "mesh-local-rate-limit": 9000, "retried-attempt": 0}, 105, 21000, 5),
    ("D", "corrected"): ({"canary-route": 0, "mesh-local-rate-limit": 0, "retried-attempt": 2400}, 1200, 30000, 40),
    ("D", "part1"):     ({"canary-route": 0, "mesh-local-rate-limit": 0, "retried-attempt": 2400}, 1200, 30000, 40),
    ("E", "corrected"): ({"canary-route": 0, "mesh-local-rate-limit": 0, "retried-attempt": 0}, 12, 30000, 0.4),
    ("E", "part1"):     ({"canary-route": 0, "mesh-local-rate-limit": 0, "retried-attempt": 0}, 12, 30000, 0.4),
}


def _evaluate(run, config):
    return evaluate_requests(run.observations, SERVICE, config, run.start, run.end, run.rps,
                             metric_samples=run.metrics)


def _check(ev, excluded, errors, total, burn):
    removed = {r.rule_id: r.removed for r in ev.indicator.rules}
    assert removed == excluded
    assert (ev.indicator.bad, ev.indicator.total) == (errors, total)
    # The statement quotes burns rounded to one or two significant figures.
    assert ev.single_window_burn == pytest.approx(burn, rel=0.05)
    # R1 / Appendix A.3: the metric path is an independent route to the same answer.
    assert ev.paths_agree is True, ev.warnings


@pytest.mark.parametrize("scenario,reading", sorted(EXPECTED))
def test_user_visible_indicator(scenario, reading, slo_config):
    ev = _evaluate(load_run(scenario, reading), slo_config)
    _check(ev, *EXPECTED[(scenario, reading)])


def test_counterfactual_without_canary_rule(slo_config):
    ev = _evaluate(load_run("B"), slo_config)
    canary = next(r for r in ev.indicator.rules if r.rule_id == "canary-route")
    assert canary.sli_without_rule == pytest.approx(1 - 4260 / 30000)
    assert "is_canary = true" in canary.explanation
    assert "4,242" in canary.explanation


def test_disabling_a_rule_recomputes_without_reingest(slo_raw):
    raw = copy.deepcopy(slo_raw)
    for rule in raw["exclusions"]:
        if rule["id"] == "canary-route":
            rule["enabled"] = False
    ev = _evaluate(load_run("B"), parse_slo_config(raw, version="v2"))
    assert (ev.indicator.bad, ev.indicator.total) == (4260, 30000)
    assert ev.config_version == "v2"
    canary = next(r for r in ev.indicator.rules if r.rule_id == "canary-route")
    assert canary.removed == 0 and canary.matched == 4242


def test_objective_change_moves_burn_and_tiers(slo_raw):
    run = load_run("C")
    strict = _evaluate(run, parse_slo_config(slo_raw))
    raw = copy.deepcopy(slo_raw)
    raw["services"][SERVICE]["objective"] = 0.99
    loose = _evaluate(run, parse_slo_config(raw, version="v2"))
    assert strict.single_window_burn == pytest.approx(5)
    assert loose.single_window_burn == pytest.approx(0.5)
    assert strict.page and not loose.page


def test_long_window_assumption_is_explicit(slo_raw):
    run = load_run("A")
    sustained = _evaluate(run, parse_slo_config(slo_raw))
    raw = dict(slo_raw, long_window_assumption="prior_clean")
    clean = _evaluate(run, parse_slo_config(raw))
    t1s, t1c = sustained.tiers[0], clean.tiers[0]
    assert t1s.long.burn == pytest.approx(142) and t1s.firing
    assert t1c.long.burn == pytest.approx(11.83, abs=0.01) and not t1c.firing   # errata #5
    assert t1c.short.burn == pytest.approx(142) and t1c.short.assumption is None
    assert "prior 55m was clean" in t1c.assumption


def test_paging_decisions(slo_config):
    pages = {s: _evaluate(load_run(s), slo_config).page for s in "ABCDE"}
    assert pages == {"A": True, "B": False, "C": True, "D": True, "E": False}


def test_budget_charged_on_user_visible_only(slo_config):
    ev = _evaluate(load_run("D"), slo_config)
    assert ev.budget.total == pytest.approx(0.001 * 100 * 86400 * 30)
    assert ev.budget.consumed == 1200          # not the 3,600 failed attempts
    assert 0 < ev.budget.remaining_ratio < 1


@pytest.mark.slow
def test_numbers_hold_for_another_seed(tmp_path, slo_config):
    if not MAKE_FIXTURES.exists():
        pytest.skip("organizer tools not present")
    generate_fixtures(MAKE_FIXTURES, 7, tmp_path)
    for (scenario, reading), expected in EXPECTED.items():
        ev = _evaluate(load_run(scenario, reading, root=tmp_path), slo_config)
        _check(ev, *expected)


def test_fixtures_present():
    assert (FIXTURES / "scenario-A.compact.json").exists(), f"fixtures missing at {FIXTURES}"
