"""Acceptance R10 variants (statement sections 18-19): attribution by mechanism. Owner: Omi.

What each variant must show is read from the fixture itself (context and change events),
never from ids: the protocol, the mesh mode, the proxy stats matcher, the audit source.
"""

from __future__ import annotations

from omi_support import attribution, env, fixtures, fresh_fixtures, load, run_case  # noqa: F401

V = "advanced/variants/"


def _run(env, fixtures, name):  # noqa: F811
    data = load(fixtures, V + name + ".json")
    return data, attribution(env[0], run_case(env, data))


def test_http2_names_the_h2_limit_and_rules_out_the_red_herring(env, fixtures):  # noqa: F811
    data, att = _run(env, fixtures, "http2")
    assert data["context"]["protocol"] == "HTTP/2"
    assert att["verdict"] == "attributed" and att["cause"]["field"].endswith("http2MaxRequests")
    obj = att["cause"]["object_ref"]
    herring = [
        r for r in att["ruled_out"] if f"{obj} " in r["description"] and "maxConnections" in r["description"]
    ]
    assert herring and "same commit" in herring[0]["reason"]
    assert not any("pending_overflow" in m or "cx_overflow" in m for m in att["missing_evidence"])


def test_ambient_waypoint_says_the_limit_is_shared(env, fixtures):  # noqa: F811
    data, att = _run(env, fixtures, "ambient-waypoint")
    waypoint = data["context"]["waypoints"][0]
    assert (
        att["verdict"] == "attributed" and att["cause"]["object_ref"] == f"DestinationRule/{waypoint['for']}"
    )
    assert any("waypoint" in u and "every caller" in u for u in att["unknowns"])


def test_stats_missing_names_the_stat_that_is_not_collected(env, fixtures):  # noqa: F811
    data, att = _run(env, fixtures, "stats-missing")
    collected = " ".join(data["context"]["proxy_stats_matcher"]["inclusionRegexps"])
    assert "pending" not in collected
    assert any("pending_overflow" in m for m in att["missing_evidence"])
    assert "no distinguishing signal" in att["cause"]["reason"]


def test_outlier_partial_is_degraded_not_down(env, fixtures):  # noqa: F811
    _, att = _run(env, fixtures, "outlier-partial")
    assert att["verdict"] == "attributed" and att["failure_mode"] == "host_ejection"
    assert "outlierDetection" in att["cause"]["field"]
    assert any("no errors above the baseline" in u for u in att["unknowns"])


def test_outlier_full_is_host_ejection_with_503_UH(env, fixtures):  # noqa: F811
    _, att = _run(env, fixtures, "outlier-full")
    assert att["verdict"] == "attributed" and att["failure_mode"] == "host_ejection"
    assert "outlierDetection" in att["cause"]["field"]
    assert not any("no errors above the baseline" in u for u in att["unknowns"])


def test_authorship_ambiguity_finds_the_kubectl_edit(env, fixtures):  # noqa: F811
    data, att = _run(env, fixtures, "authorship-ambiguity")
    edits = [c for c in data["change_events"] if c["source"] == "k8s_audit" and c.get("verb") == "update"]
    assert edits and att["verdict"] == "attributed" and att["cause"]["source"] == "k8s_audit"
    for c in data["change_events"]:
        if c["source"] == "git" and c.get("sha") and c.get("path", "").endswith(".yaml"):
            assert any(c["sha"] in r["description"] for r in att["ruled_out"]), c["sha"]


def test_flux_slow_blames_the_commit_not_the_out_of_band_fix(env, fixtures):  # noqa: F811
    data, att = _run(env, fixtures, "gitops-flux-slow")
    assert att["verdict"] == "attributed" and att["cause"]["source"] == "git"
    fix = [
        r for r in att["ruled_out"] if r["description"].startswith("k8s_audit") and "raised" in r["reason"]
    ]
    assert fix, "the out-of-band fix raised the limit and is ruled out"
