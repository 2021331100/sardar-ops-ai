import json

import pytest

from sardar.domain.attribution import classify as c
from sardar.domain.attribution.mechanism import (
    direction_supports,
    field_matches_mode,
    field_matches_signal,
    mesh_can_cause,
)


@pytest.mark.parametrize(
    ("status", "flags", "reporter", "mode"),
    [
        (503, "UO", "source", c.POOL_OVERFLOW),
        (503, "UH", "source", c.HOST_EJECTION),
        (504, "UT", "source", c.DEADLINE),
        (504, "-", "source", c.DEADLINE),
        (503, "URX", "source", c.RETRY_EXHAUSTED),
        (429, "RL", "source", c.RATE_LIMITED),
        (429, None, "source", c.RATE_LIMITED),
        (503, "UC", "source", c.UPSTREAM_RESET),
        (503, "-", "destination", c.UPSTREAM_ERROR),
        ("503", "UO,URX", "source", c.POOL_OVERFLOW),
        (200, "-", "source", c.NONE),
    ],
)
def test_classify_table(status, flags, reporter, mode):
    assert c.classify(status, flags, reporter).mode == mode


def test_overflow_names_the_metric_that_counts_the_503s():
    fc = c.classify(503, "UO", "source")
    assert fc.distinguishing_metrics[0] == "envoy_cluster_upstream_rq_pending_overflow"
    assert fc.is_mesh_limit


def test_log_text_from_fixture_is_classified(load_fixture):
    data = load_fixture("corrected/scenario-A.compact.json")
    for line in data["log_lines"]:
        msg = json.loads(line["message"]).get("msg", "")
        flag = c.flag_from_log_text(msg)
        expected = line.get("response_flags")
        if expected and expected != "-":
            assert flag == expected
        else:
            assert flag is None


def test_tally_distinguishes_mesh_limit_from_genuine_upstream_error():
    mesh = c.ModeTally()
    mesh.add(c.classify(503, "UO", "source"), 4260)
    assert mesh.dominant() == c.POOL_OVERFLOW
    assert not mesh.genuine_upstream_error()
    assert "reporter=source" in mesh.discriminator()

    app = c.ModeTally()
    app.add(c.classify(503, "-", "source"), 900)
    app.add(c.classify(503, "-", "destination"), 900)
    assert app.genuine_upstream_error()
    assert "both reporters" in app.discriminator()


def test_mechanism_fields():
    assert field_matches_mode("trafficPolicy.connectionPool.tcp.maxConnections", c.POOL_OVERFLOW)
    assert field_matches_mode("trafficPolicy.connectionPool.http.http1MaxPendingRequests", c.POOL_OVERFLOW)
    assert not field_matches_mode("http[0].timeout", c.POOL_OVERFLOW)
    assert field_matches_mode("http[0].timeout", c.DEADLINE)
    assert field_matches_mode("trafficPolicy.outlierDetection.consecutive5xxErrors", c.HOST_EJECTION)
    assert not mesh_can_cause(c.UPSTREAM_ERROR)


def test_http2_signal_points_at_http2_limit_not_max_connections():
    signal = "envoy_cluster_upstream_rq_active_overflow"
    assert field_matches_signal("trafficPolicy.connectionPool.http.http2MaxRequests", signal)
    assert not field_matches_signal("trafficPolicy.connectionPool.tcp.maxConnections", signal)


def test_direction_from_fixture_revisions(load_fixture):
    revs = load_fixture("corrected/scenario-A.compact.json")["config_revisions"]
    verdicts = {r["commit_sha"] + r["field"]: direction_supports(c.POOL_OVERFLOW, r["previous_value"], r["current_value"])
                for r in revs}
    lowered = [v for v in verdicts.values() if v.supports is True]
    raised = [v for v in verdicts.values() if v.supports is False]
    assert lowered and raised  # the older revision raised the limit and is ruled out
    assert direction_supports(c.DEADLINE, "2s", "3s").supports is False
    assert direction_supports(c.DEADLINE, "3s", "500ms").supports is True
