"""Observe output: contract-shaped SliReport / Impact fields and anomaly detection with a
meaning-based signature. Expectations follow measured impact, not scenario letters."""
from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

import pytest
from conftest import FIXTURES, load_run

from sardar.domain.impact.assess import assess_impact, parse_impact_spec
from sardar.domain.slo.evaluate import evaluate_requests
from sardar.domain.slo.longrun import LongEvaluator, parse_long_slis
from sardar.domain.slo.report import detect, detect_long, impact_fields, signature, sli_report_fields

SERVICE = "payments-api"
SLI_REPORT_FIELDS = {
    "service", "run_id", "path", "objective", "window_days", "budgeting_method", "total", "good", "bad", "sli",
    "error_rate", "raw_total", "raw_bad", "raw_error_rate", "single_window_burn", "tiers", "exclusions",
    "budget_total", "budget_consumed", "budget_remaining_ratio", "page", "evidence", "computed_at",
    "config_version"}
IMPACT_FIELDS = {
    "affected_services", "affected_routes", "affected_pods", "user_visible_requests", "user_visible_errors",
    "user_visible_rate", "internal_attempts", "internal_errors", "internal_rate", "amplification",
    "amplification_counters", "severity", "severity_reason", "evidence"}
ANOMALY_FIELDS = {"run_id", "service", "kind", "signature", "detected_at", "sli", "detail"}


@pytest.fixture(scope="module")
def spec(slo_raw):
    return parse_impact_spec(slo_raw.get("impact"))


def _both(scenario, slo_config, spec, reading="corrected"):
    run = load_run(scenario, reading)
    ev = evaluate_requests(run.observations, SERVICE, slo_config, run.start, run.end, run.rps,
                           metric_samples=run.metrics)
    return run, ev, assess_impact(ev, run.metrics, run.loaded.context, spec)


def test_report_and_impact_have_exactly_the_contract_fields(slo_config, spec):
    run, ev, imp = _both("D", slo_config, spec)
    rep = sli_report_fields(ev, "RUN-1", run.end)
    assert set(rep) == SLI_REPORT_FIELDS
    assert (rep["total"], rep["bad"]) == (30000, 1200) and rep["page"]
    assert {e["rule_id"] for e in rep["exclusions"]} >= {"retried-attempt"}
    assert set(rep["tiers"][0]) == {"tier", "long_window", "short_window", "threshold", "long_burn",
                                    "short_burn", "firing", "assumption"}
    fields = impact_fields(imp)
    assert set(fields) == IMPACT_FIELDS
    assert fields["severity"] == "SEV-1" and fields["amplification"] == pytest.approx(3)
    assert all(set(e) == {"kind", "id", "query", "note"} for e in fields["evidence"])


@pytest.mark.parametrize("scenario", ["A", "B", "C", "D", "E"])
def test_request_and_metric_reports_agree(scenario, slo_config, spec):
    run, ev, _ = _both(scenario, slo_config, spec)
    req = sli_report_fields(ev, "RUN-1", run.end, "request")
    met = sli_report_fields(ev, "RUN-1", run.end, "metric")
    assert (req["total"], req["bad"]) == (met["total"], met["bad"])
    assert met["path"] == "metric" and met["evidence"]
    stored = {m.id for m in run.metrics}
    assert {e["id"] for e in met["evidence"]} <= stored


def test_kind_follows_the_measured_scope(slo_config, spec):
    seen = {}
    for s in "ABCDEFGH":
        run, ev, imp = _both(s, slo_config, spec)
        d = detect(ev, imp, "RUN-1", run.end)
        assert d.proceed and len(d.anomalies) == 1
        a = d.anomalies[0]
        assert set(a) == ANOMALY_FIELDS
        seen[imp.severity.scope] = a["kind"]
        assert a["detail"]["page"] == ev.page
    assert seen["service"] == "availability"
    assert seen.get("subset") == "canary"
    assert seen.get("replica") == "pod"


def test_signature_is_meaning_not_ids(slo_config, spec):
    run, ev, imp = _both("A", slo_config, spec)
    a = detect(ev, imp, "RUN-7", run.end, upstream="ledger-service").anomalies[0]
    assert a["signature"] == "RUN-7:payments-api:availability:ledger-service"
    assert "REQ-" not in a["signature"] and "MS-" not in a["signature"]
    again = detect(ev, imp, "RUN-7", run.end + timedelta(minutes=5), upstream="ledger-service").anomalies[0]
    assert again["signature"] == a["signature"]                         # same fault deduplicates
    assert signature("RUN-7", SERVICE, "pod") == "RUN-7:payments-api:pod"


def test_healthy_window_does_not_open_an_incident(slo_config, spec):
    run = load_run("A")
    healthy = [SimpleNamespace(**{**vars(o), "outcome": "success"}) for o in run.observations]
    ev = evaluate_requests(healthy, SERVICE, slo_config, run.start, run.end, run.rps)
    imp = assess_impact(ev, [], {}, spec)
    d = detect(ev, imp, "RUN-1", run.end)
    assert not d.proceed and d.anomalies == []
    assert d.reason.startswith("no user-visible burn")


def test_long_window_latency_merchant_and_no_data(slo_raw, slo_config):
    from sardar.adapters.ingest.fixture_loader import FixtureLoader
    specs = {s.id: s for s in parse_long_slis(slo_raw["long_window"])}
    timeline, series, _ = FixtureLoader(FIXTURES).load_counters("advanced/scenario-N.json")
    end = timeline.time_of(timeline.points - 1)

    lat = detect_long(LongEvaluator(series, timeline, specs["latency-300ms"], slo_config.ladder).at(),
                      "RUN-1", SERVICE, "latency", end)
    assert lat.proceed and lat.anomalies[0]["kind"] == "latency"
    assert lat.anomalies[0]["signature"] == "RUN-1:payments-api:latency"

    mer = detect_long(LongEvaluator(series, timeline, specs["merchant"], slo_config.ladder).at(),
                      "RUN-1", SERVICE, "merchant", end)
    assert mer.proceed
    for a in mer.anomalies:
        assert a["detail"]["group"] and a["signature"].endswith(":" + a["detail"]["group"])

    avail = LongEvaluator(series, timeline, specs["availability"], slo_config.ladder)
    fired = next(f for k, f, _ in avail.alert_timeline() if k == "no_data")
    gap = detect_long(avail.at(fired), "RUN-1", SERVICE, "availability", timeline.time_of(fired))
    assert [a["kind"] for a in gap.anomalies] == ["no_data"] and not gap.anomalies[0]["detail"]["page"]

    quiet = detect_long(avail.at(), "RUN-1", SERVICE, "availability", end)
    assert not quiet.proceed
