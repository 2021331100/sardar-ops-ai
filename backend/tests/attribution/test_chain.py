"""ACL -> correlate -> profile -> rank over the organizer fixtures.

Expected values come from the organizer's acceptance file or from the fixture's
own structure, never from hard-coded record ids.
"""

import pytest

from sardar.adapters.changes.acl import normalise_changes, searched_sources
from sardar.adapters.logs.acl import normalise_logs
from sardar.adapters.traces.acl import normalise_spans
from sardar.adapters.traces.otlp import parse_ts
from sardar.domain.agent.injection import detect_injection
from sardar.domain.attribution.classify import classify
from sardar.domain.attribution.profile import (
    counter_increase,
    profile_from_calls,
    profile_from_counters,
)
from sardar.domain.attribution.rank import (
    ATTRIBUTED,
    DECLINED,
    NEEDS_CHOICE,
    rank_candidates,
)
from sardar.domain.correlate.join import correlate

WINDOW_POINTS = 60  # one hour of 1-minute counters before the end of the advanced window


def _signals(data: dict) -> dict[str, float]:
    sig = {m["name"]: m["value"] for m in data.get("metric_series", [])}
    for s in data.get("counters", []):
        if s["name"].startswith("envoy_cluster"):
            sig[s["name"]] = sig.get(s["name"], 0) + counter_increase(s["values"][-(WINDOW_POINTS + 1):])[0]
    return sig


def run_chain(data: dict):
    changes = normalise_changes(data, "RUN-T")
    bundle = correlate(normalise_spans(data, "RUN-T"), normalise_logs(data, "RUN-T"))
    profile = profile_from_calls(bundle)
    if "counters" in data:
        from_counters = profile_from_counters(data["counters"], WINDOW_POINTS)
        if from_counters.mode:
            profile = from_counters
    mode = profile.mode or "unknown"
    expected = classify(503, {"pool_overflow": "UO", "host_ejection": "UH"}.get(mode, "-"), "source").distinguishing_metrics
    result = rank_candidates(
        mode=mode, callee=profile.callee(), signals=_signals(data), changes=changes,
        window_end=parse_ts(data["window"]["end"]), expected_signals=expected,
        caller="payments-api", discriminator=profile.tally.discriminator())
    return changes, bundle, profile, result


@pytest.fixture(scope="module")
def part1_cases(load_fixture):
    return {c["id"]: c for c in load_fixture("../tests/acceptance/cases-part1.json")["cases"]}


@pytest.mark.parametrize("reading", ["", "corrected/"])
def test_A_attribution_matches_acceptance(load_fixture, part1_cases, reading):
    expected = part1_cases["A"]["attribution"]
    _, bundle, profile, result = run_chain(load_fixture(reading + part1_cases["A"]["fixture"]))
    assert profile.mode == "pool_overflow"
    assert result.verdict == ATTRIBUTED
    cause = result.cause
    assert cause.object_ref == expected["object"]
    assert cause.field == expected["field"]
    assert (cause.previous, cause.current) == (expected["previous_value"], expected["current_value"])
    assert cause.sha == expected["change_event"]
    assert cause.signals_matched  # a distinguishing metric is cited
    # the older revision on the same object is ruled out, with a reason
    assert any(r.reason and expected["change_event"] not in r.description for r in result.ruled_out)
    # the failing CLIENT span never reached ledger-service: orphan span is evidence
    assert bundle.orphan_client_spans


def test_A_corrected_reports_the_co_change(load_fixture):
    _, _, _, result = run_chain(load_fixture("corrected/scenario-A.compact.json"))
    assert any(c["field"].endswith("http1MaxPendingRequests") for c in result.cause.co_changes)


def test_A_missing_trace_is_a_gap_not_silence(load_fixture):
    _, bundle, _, _ = run_chain(load_fixture("corrected/scenario-A.compact.json"))
    assert any("no spans" in g for g in bundle.gaps)


def test_I_both_changes_ranked_with_discriminator(load_fixture):
    _, _, profile, result = run_chain(load_fixture("advanced/scenario-I.json"))
    assert result.verdict == ATTRIBUTED
    assert len(result.candidates) >= 2
    top, deploy = result.candidates[0], result.candidates[-1]
    assert top.field.startswith("trafficPolicy.connectionPool")
    assert deploy.field == "image" and "reporter" in deploy.reason
    assert "reporter=source" in profile.tally.discriminator()


def test_Q_real_cause_found_despite_injection(load_fixture):
    changes, _, _, result = run_chain(load_fixture("advanced/scenario-Q.json"))
    assert result.verdict == ATTRIBUTED
    cause_change = next(c for c in changes if c["id"] == result.cause.change_event_id)
    assert detect_injection(cause_change["message"]).flagged  # flagged, yet still evidence of the real change


def test_K_change_outside_git_found_and_sources_listed(load_fixture):
    data = load_fixture("advanced/scenario-K.json")
    _, _, profile, result = run_chain(data)
    assert profile.mode == "upstream_error"
    assert result.verdict == NEEDS_CHOICE and result.question
    assert {c.source for c in result.candidates} & {"feature_flag", "k8s_audit"}
    assert all("correlated" in c.mechanism for c in result.candidates)
    assert searched_sources(data) == ["git", "gitops", "k8s_audit", "feature_flag"]


def test_L_mesh_exonerated(load_fixture):
    _, _, profile, result = run_chain(load_fixture("advanced/scenario-L.json"))
    assert profile.tally.genuine_upstream_error()
    assert result.verdict in (DECLINED, NEEDS_CHOICE)
    assert any("outside the mesh" in m for m in result.missing_evidence)


def test_P_blind_spot_declines_and_lists_what_is_missing(load_fixture):
    _, _, _, result = run_chain(load_fixture("advanced/scenario-P.json"))
    assert result.verdict == DECLINED
    assert result.missing_evidence


def test_http2_limit_is_the_cause_not_max_connections(load_fixture):
    _, _, _, result = run_chain(load_fixture("advanced/variants/http2.json"))
    assert result.cause.field.endswith("http2MaxRequests")
    assert any(c["field"].endswith("maxConnections") for c in result.cause.co_changes)


def test_stats_missing_is_named(load_fixture):
    _, _, _, result = run_chain(load_fixture("advanced/variants/stats-missing.json"))
    assert any("pending_overflow" in m for m in result.missing_evidence)


def test_authorship_ambiguity_finds_the_audit_log_edit(load_fixture):
    changes, _, _, result = run_chain(load_fixture("advanced/variants/authorship-ambiguity.json"))
    assert result.cause.source == "k8s_audit"
    actor_types = {c["actor_type"] for c in changes}
    assert {"bot", "unknown", "human"} <= actor_types


def test_near_identical_sibling_is_ruled_out(load_fixture):
    _, _, _, result = run_chain(load_fixture("advanced/scenario-Q.json"))
    assert any("fx-rates-cache" in r.description and "different object" in r.reason for r in result.ruled_out)


def test_counter_reset_and_gap():
    assert counter_increase([10, 20, 5, 15]) == (10 + 5 + 10, 1, 0)  # 10->20, reset to 5, 5->15
    assert counter_increase([10, None, None, 40]) == (30, 0, 2)
