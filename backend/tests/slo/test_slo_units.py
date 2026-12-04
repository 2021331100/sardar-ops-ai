from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from sardar.app.config import load_yaml
from sardar.domain.slo.budget import error_budget
from sardar.domain.slo.burn import evaluate_ladder, parse_duration, window_burn
from sardar.domain.slo.config import ExclusionSpec, LadderTier, SloConfigError, parse_slo_config
from sardar.domain.slo.exclusions import ExclusionRule
from sardar.domain.slo.indicator import compute_indicator

T0 = datetime(2026, 12, 3, tzinfo=UTC)


def obs(**kw):
    base = {"ts": T0, "service": "svc", "outcome": "success", "attempt_number": 1, "is_canary": False,
                "mesh_rejected": False, "route": "/x"}
    base.update(kw)
    return SimpleNamespace(**base)


def test_operator_suffixes_and_description():
    rule = ExclusionRule(ExclusionSpec("r", True, {"attempt_number_gt": 1, "route_in": ["/x"]}))
    assert rule.matches(obs(attempt_number=2))
    assert not rule.matches(obs(attempt_number=1))
    assert not rule.matches(obs(attempt_number=2, route="/y"))
    assert rule.describe() == "attempt_number > 1 and route in ['/x']"


def test_new_rule_needs_only_config():
    rule = ExclusionRule(ExclusionSpec("health", True, {"route": "/healthz"}))
    res = compute_indicator([obs(route="/healthz", outcome="error"), obs()], [rule])
    assert (res.total, res.bad, res.rules[0].removed) == (1, 0, 1)


def test_missing_field_never_matches():
    rule = ExclusionRule(ExclusionSpec("r", True, {"tenant": "x"}))
    assert not rule.matches(obs())


def test_overlapping_rules_count_once_in_total():
    a = ExclusionRule(ExclusionSpec("a", True, {"is_canary": True}))
    b = ExclusionRule(ExclusionSpec("b", True, {"mesh_rejected": True}))
    res = compute_indicator([obs(is_canary=True, mesh_rejected=True, outcome="error"), obs()], [a, b])
    assert res.total == 1 and res.excluded == 1
    assert [r.removed for r in res.rules] == [1, 1]
    # Turning off only one rule still leaves the request excluded by the other.
    assert [r.sli_without_rule for r in res.rules] == [1.0, 1.0]


def test_empty_input_is_not_a_division_error():
    res = compute_indicator([], [])
    assert res.total == 0 and res.error_rate == 0.0 and res.sli == 1.0


@pytest.mark.parametrize("text,expected", [("5m", 300), ("1h", 3600), ("3d", 259200), ("30s", 30)])
def test_parse_duration(text, expected):
    assert parse_duration(text).total_seconds() == expected


def test_parse_duration_rejects_garbage():
    with pytest.raises(ValueError):
        parse_duration("soon")


def test_window_with_no_data_has_no_burn():
    w = window_burn((), T0, T0 + timedelta(minutes=5), "5m", 0.999, "sustained")
    assert w.burn is None


_LADDER = (LadderTier(1, "1h", "5m", 14.4, "page"), LadderTier(2, "6h", "30m", 6, "page"),
           LadderTier(3, "1d", "2h", 3, "page"))


def _seven_x_over_five_minutes():
    # 1,000 requests across 5 minutes, 7 bad: 0.7% = 7x on a 99.9% objective
    return tuple((T0 + timedelta(seconds=i * 0.3), i < 7) for i in range(1000))


def test_tiers_beyond_the_data_read_prior_clean_when_asked():
    end = T0 + timedelta(minutes=5)
    plain = evaluate_ladder(_seven_x_over_five_minutes(), T0, end, _LADDER, 0.999, "sustained")
    capped = evaluate_ladder(_seven_x_over_five_minutes(), T0, end, _LADDER, 0.999, "sustained",
                             prior_clean_beyond_data=True)
    assert [t.firing for t in plain] == [False, True, True]
    assert [t.firing for t in capped] == [False, False, False]
    assert capped[0].long.burn == pytest.approx(7)                      # the 5m-short tier keeps the setting
    assert capped[1].short.burn == pytest.approx(7 * 5 / 30)
    assert "was clean" in capped[1].assumption


def test_prior_clean_beyond_data_readings_from_config():
    cfg = parse_slo_config(load_yaml("slo"))
    assert cfg.prior_clean_beyond_data_readings == ("part1",)


def test_budget_never_negative():
    b = error_budget(0.999, 30, 1.0, consumed_bad=10**9)
    assert b.remaining_ratio == 0.0 and b.consumed_ratio > 1


def _raw(**over):
    raw = {"services": {"svc": {"objective": 0.999}},
           "burn_rate_ladder": [{"tier": 1, "long": "1h", "short": "5m", "factor": 14.4}]}
    raw.update(over)
    return raw


@pytest.mark.parametrize("raw,field", [
    (_raw(services={"svc": {"objective": 1.5}}), "objective"),
    (_raw(services={"svc": {"objective": 0.99, "budgeting_method": "weekly"}}), "budgeting_method"),
    (_raw(long_window_assumption="hope"), "long_window_assumption"),
    (_raw(exclusions=[{"id": "x", "match": {}}]), "match"),
    (_raw(exclusions=[{"id": "x", "match": {"a": 1}}, {"id": "x", "match": {"b": 1}}]), "duplicated"),
    (_raw(burn_rate_ladder=[]), "burn_rate_ladder"),
])
def test_invalid_config_names_the_field(raw, field):
    with pytest.raises(SloConfigError, match=field):
        parse_slo_config(raw)
