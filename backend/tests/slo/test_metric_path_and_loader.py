from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from conftest import FIXTURES, load_run

from sardar.adapters.ingest.fixture_loader import FixtureError, FixtureLoader
from sardar.domain.slo.config import SloConfigError, parse_slo_config
from sardar.domain.slo.evaluate import evaluate_requests
from sardar.domain.slo.metric_path import compute_metric_indicator

SERVICE = "payments-api"


def _metric(run, config):
    enabled = {s.id: s.enabled for s in config.exclusions}
    return compute_metric_indicator(run.metrics, SERVICE, config.metric_path, enabled)


# ---------- metric path ----------

def test_metric_path_canary_from_rollout_labels(slo_config):
    m = _metric(load_run("B"), slo_config)
    assert (m.raw_bad, m.raw_total) == (4260, 30000)          # aggregate series, no double count
    assert (m.bad, m.total) == (18, 25758)
    canary = next(r for r in m.rules if r.rule_id == "canary-route")
    assert canary.removed == 4242
    assert canary.sli_without_rule == pytest.approx(1 - 4260 / 30000)
    assert "rollout = canary" in canary.note


def test_metric_path_rate_limit_from_status_label(slo_config):
    m = _metric(load_run("C"), slo_config)
    assert (m.raw_bad, m.raw_total) == (9105, 30000)          # 429 + 503 breakdowns summed
    assert (m.bad, m.total) == (105, 21000)


def test_metric_path_retries_never_reach_edge_counters(slo_config):
    m = _metric(load_run("D"), slo_config)
    retried = next(r for r in m.rules if r.rule_id == "retried-attempt")
    assert retried.removed == 0 and "not attempts" in retried.note
    assert (m.bad, m.total) == (1200, 30000)


def test_disabled_rule_changes_metric_path_too(slo_raw):
    raw = copy.deepcopy(slo_raw)
    for rule in raw["exclusions"]:
        if rule["id"] == "mesh-local-rate-limit":
            rule["enabled"] = False
    m = _metric(load_run("C"), parse_slo_config(raw))
    assert (m.bad, m.total) == (9105, 30000)


def test_scrape_gap_is_reported_not_counted_as_zero(slo_config):
    t = datetime(2026, 12, 3, tzinfo=UTC)
    samples = [
        SimpleNamespace(id="M1", name="http_requests_total", labels={"service": SERVICE, "source": "gateway-edge"},
                        window_start=t, window_end=t, value=None),
        SimpleNamespace(id="M2", name="http_requests_errors_total",
                        labels={"service": SERVICE, "source": "gateway-edge"}, window_start=t, window_end=t, value=3),
    ]
    m = compute_metric_indicator(samples, SERVICE, slo_config.metric_path, {})
    assert m.gaps == ("M1",)
    assert m.series_ids == ("M2",)


def test_disagreeing_paths_raise_a_warning(slo_config):
    run = load_run("A")
    tampered = [SimpleNamespace(**{**vars(s), "value": 1.0}) if s.name == "http_requests_errors_total" else s
                for s in run.metrics]
    ev = evaluate_requests(run.observations, SERVICE, slo_config, run.start, run.end, run.rps,
                           metric_samples=tampered)
    assert ev.paths_agree is False
    assert any("disagree" in w for w in ev.warnings)


def test_metric_path_rule_must_exist(slo_raw):
    raw = copy.deepcopy(slo_raw)
    raw["metric_path"]["exclusions"]["no-such-rule"] = {"x": "y"}
    with pytest.raises(SloConfigError, match="no-such-rule"):
        parse_slo_config(raw)


# ---------- fixture loader ----------

def test_loader_normalises_to_utc_and_derives_ids():
    loaded = FixtureLoader(FIXTURES).load("A", "corrected")
    assert loaded.window_start == datetime(2026, 12, 2, 20, 0, tzinfo=UTC)   # 02:00 +06:00
    first = loaded.requests[0]
    assert first["id"] == "REQ-00001" and first["ts"].tzinfo == UTC
    assert loaded.requests[-1]["id"] == f"REQ-{len(loaded.requests):05d}"
    assert all(m["window_end"].tzinfo == UTC for m in loaded.metrics)
    assert "corrections" in loaded.notes


def test_loader_lists_every_scenario_from_the_index_files():
    infos = FixtureLoader(FIXTURES).list_scenarios()
    parts = {i.part for i in infos}
    assert parts == {"I", "II", "variant"}
    assert len([i for i in infos if i.part == "I"]) == 8


def test_loader_rejects_unknown_reading_and_missing_file(tmp_path):
    with pytest.raises(FixtureError, match="reading"):
        FixtureLoader(FIXTURES).load("A", "draft")
    with pytest.raises(FixtureError, match="not found"):
        FixtureLoader(tmp_path).load("A", "part1")


def test_loader_names_a_missing_column(tmp_path):
    bad = {"window": {"start": "2026-12-03T02:00:00+06:00", "end": "2026-12-03T02:05:00+06:00"},
           "request_observations": {"columns": ["timestamp", "route"], "rows": []}}
    (tmp_path / "scenario-Z.compact.json").write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(FixtureError, match="outcome"):
        FixtureLoader(tmp_path).load("Z", "part1")


def test_loader_refuses_naive_timestamps(tmp_path):
    bad = {"window": {"start": "2026-12-03T02:00:00", "end": "2026-12-03T02:05:00"},
           "request_observations": {"columns": [], "rows": []}}
    (tmp_path / "scenario-Z.compact.json").write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(FixtureError, match="offset"):
        FixtureLoader(tmp_path).load("Z", "part1")
