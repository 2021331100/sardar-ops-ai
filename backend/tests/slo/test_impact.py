"""R3 on the fixtures: blast radius, internal vs user-visible split, amplification, severity."""
from __future__ import annotations

import pytest
from conftest import load_run

from sardar.domain.impact.assess import assess_impact, parse_impact_spec
from sardar.domain.impact.graph import DependencyGraph
from sardar.domain.impact.severity import decide_severity
from sardar.domain.slo.evaluate import evaluate_requests

SERVICE = "payments-api"


@pytest.fixture(scope="module")
def spec(slo_raw):
    return parse_impact_spec(slo_raw.get("impact"))


def _impact(scenario, slo_config, spec, reading="corrected"):
    run = load_run(scenario, reading)
    ev = evaluate_requests(run.observations, SERVICE, slo_config, run.start, run.end, run.rps,
                           metric_samples=run.metrics)
    return assess_impact(ev, run.metrics, run.loaded.context, spec)


@pytest.mark.parametrize("reading", ["corrected", "part1"])
def test_D_amplification_both_readings(reading, slo_config, spec):
    imp = _impact("D", slo_config, spec, reading)
    amp = imp.amplification
    assert (imp.user_visible_errors, imp.user_visible_requests) == (1200, 30000)
    assert (imp.internal_errors, imp.internal_attempts) == (3600, 32400)
    assert amp.internal_error_rate_part1 == pytest.approx(0.12)          # Part I: 12% / 4% = 3
    assert amp.internal_error_rate_part1 / imp.user_visible_rate == pytest.approx(3)
    assert amp.failed_attempt_rate == pytest.approx(0.111, abs=0.001)    # errata #4
    assert amp.attempts_per_failed_request == pytest.approx(3)
    assert amp.load_amplification == pytest.approx(1.08)
    assert amp.counters()["upstream_rq_total"] == 32400 and amp.counters()["upstream_rq_retry"] == 2400
    assert set(amp.series_ids) <= set(imp.evidence_series)


def test_D_budget_charged_on_user_visible_only(slo_config, spec):
    imp = _impact("D", slo_config, spec)
    assert imp.severity.severity == "SEV-1"
    assert "1,200 of 30,000" in imp.severity.reason


def test_E_one_pod_is_sev2_with_pod_named(slo_config, spec):
    imp = _impact("E", slo_config, spec)
    assert imp.severity.severity == "SEV-2" and not imp.severity.page
    assert imp.scope == "replica"
    assert imp.affected_pods and all(p.startswith(SERVICE) for p in imp.affected_pods)
    assert imp.affected_pods[0] in imp.severity.reason
    assert "5 of 6 replicas ready" in imp.severity.reason
    assert imp.affected_services == ()           # the service is not named as the cause


def test_A_sev1_names_tier_and_threshold(slo_config, spec):
    imp = _impact("A", slo_config, spec)
    assert imp.severity.severity == "SEV-1"
    assert "tier 1" in imp.severity.reason and "14.4x" in imp.severity.reason
    assert imp.affected_services == ("gateway-edge", SERVICE)
    assert {r.route for r in imp.affected_routes} == {"/v1/payments/charge", "/v1/payments/refund",
                                                       "/v1/payments/status"}
    assert imp.amplification is None


def test_B_canary_is_a_subset_not_a_page(slo_config, spec):
    imp = _impact("B", slo_config, spec)
    assert imp.severity.severity == "SEV-2" and imp.scope == "subset"
    assert "4,242 failures in canary-route" in imp.severity.reason


def test_C_shed_requests_do_not_inflate_internal_rate(slo_config, spec):
    imp = _impact("C", slo_config, spec)
    assert (imp.user_visible_errors, imp.user_visible_requests) == (105, 21000)
    assert imp.amplification is None


def test_blast_radius_follows_callers_only():
    g = DependencyGraph.from_edge_path(["gateway-edge", "payments-api", ["ledger-service", "kyc-service"]])
    assert g.callers_of("ledger-service") == ["payments-api", "gateway-edge"]
    assert g.callers_of("gateway-edge") == []
    assert "kyc-service" not in g.callers_of("ledger-service")       # sibling callee, other direction
    assert not g.on_edge_path("settlement-service")


def _decide(**over):
    base = {"service": "svc", "page": False, "firing": [], "single_window_burn": 0.2, "low_traffic": False,
                "user_visible_bad": 0, "user_visible_total": 1000, "unhealthy_pods": [], "known_replicas": 6,
                "subset_failures": {}, "other_excluded_failures": {}, "on_edge_path": True}
    base.update(over)
    return decide_severity(**base)


def test_nothing_abnormal_opens_no_incident():
    assert _decide().severity is None


def test_off_edge_failures_are_internal_sev2_not_sev1():
    d = _decide(on_edge_path=False, user_visible_bad=300, page=True)
    assert d.severity == "SEV-2" and d.scope == "internal"


def test_shedding_without_user_burn_is_sev3():
    d = _decide(other_excluded_failures={"mesh-local-rate-limit": 900})
    assert d.severity == "SEV-3" and "900 failed requests removed" in d.reason


def test_low_traffic_never_pages():
    d = _decide(low_traffic=True, user_visible_bad=1, user_visible_total=3, single_window_burn=333)
    assert d.severity == "SEV-3" and "insufficient traffic" in d.reason
