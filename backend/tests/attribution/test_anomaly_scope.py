"""What fired decides the comparison: pod, canary, latency, a scoped indicator, a rejected value. Owner: Omi.

Ebratul's acceptance run found B, E, H, J and N judged on the service-wide error rate. Each case
here runs the real attribute stage with the anomaly Observe raises, on the organizer fixtures and
on a fresh seed. Expected values come from the fixture's own records, never typed in.
"""

from __future__ import annotations

import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "acceptance"))

from omi_support import (  # noqa: E402
    RUN,
    attribution,
    env,  # noqa: F401
    fixtures,  # noqa: F401
    fresh_fixtures,  # noqa: F401
    load,
)

from sardar.adapters.changes.acl import normalise_changes  # noqa: E402
from sardar.adapters.reasoning.fixture_signals import FixtureSignals  # noqa: E402
from sardar.adapters.reasoning.wiring import indicators  # noqa: E402
from sardar.adapters.traces.otlp import parse_ts  # noqa: E402
from sardar.domain.attribution.scope import Scope, rejected_values, scope_from, slice_onset  # noqa: E402
from sardar.domain.attribution.stage import AttributeStage  # noqa: E402
from sardar.domain.correlate.stage import CorrelateStage  # noqa: E402
from sardar.domain.pipeline import Pipeline  # noqa: E402
from sardar.domain.types import Anomaly, ChangeEvent, LogLine, PipelineContext, ScenarioRun  # noqa: E402


def run_scoped(env, data: dict, kind: str, detail: dict, group: str | None = None) -> str:  # noqa: F811
    """Ingest, open the incident Observe would open, run Correlate + Attribute with the production config."""
    _, svc, repo = env
    repo.ingest(RUN, data)
    start, end = parse_ts(data["window"]["start"]), parse_ts(data["window"]["end"])
    signature = f"{RUN}:payments-api:{kind}" + (f":{group}" if group else "")
    anomaly = Anomaly(RUN, "payments-api", kind, signature, end, None, {**detail, "group": group})
    incident = svc.open(anomaly, "auto-agent")
    stage = AttributeStage(repo.logs, repo.traces, repo.changes(RUN), metrics=FixtureSignals(data, RUN),
                           config={"indicators": indicators()})
    ctx = PipelineContext(run=ScenarioRun(RUN, "T", None, "corrected", start, end, end),
                          incident=incident, anomaly=anomaly)
    Pipeline([CorrelateStage(repo.logs, repo.traces), stage], svc).run(ctx, start_at="correlate")
    return incident.id


def _sli(kind: str) -> str:
    return next(k for k, v in indicators().items() if v.get("kind") == kind)


# ---------------------------------------------------------------- E: one pod
def test_E_names_the_failing_pod_and_not_the_service(env, fixtures):  # noqa: F811
    data = load(fixtures, "scenario-E.compact.json")
    # the pod the failing span was served by, from the fixture; the anomaly does not name it here
    pod = next(s["attributes"]["k8s.pod.name"] for s in data["trace_spans"] if s["status_code"] == "ERROR")
    att = attribution(env[0], run_scoped(env, data, "pod", {"page": False}))
    assert att["verdict"] == "declined" and att["cause"] is None
    assert pod in att["narrative"] and "blast radius is that replica" in att["narrative"]
    assert pod in att["missing_evidence"][0]
    whole = next(r for r in att["ruled_out"] if r["description"].endswith("as a whole"))
    assert whole["evidence"], "the pod finding cites the records that name the pod"


# ---------------------------------------------------------------- B: canary
def test_B_attributes_the_spike_to_the_canary_rollout(env, fixtures):  # noqa: F811
    data = load(fixtures, "scenario-B.compact.json")
    rollout = next(r for r in data["config_revisions"] if "canary" in (r.get("object_name") or "") + r["field"])
    att = attribution(env[0], run_scoped(env, data, "canary", {"scope": "subset"}))
    assert att["verdict"] == "attributed"
    assert att["cause"]["change_event_id"] == rollout["id"]
    assert "canary subset" in att["cause"]["reason"] and "service itself" in att["cause"]["reason"]
    assert any("as a whole" in r["description"] for r in att["ruled_out"])


def test_canary_rule_needs_every_failing_call_on_the_canary(env, fixtures):  # noqa: F811
    data = load(fixtures, "advanced/scenario-L.json")
    att = attribution(env[0], run_scoped(env, data, "availability", {"page": True}))
    assert att["verdict"] == "declined"  # genuine upstream failure: no canary rollout is blamed


# ---------------------------------------------------------------- N: latency
def test_N_is_latency_with_the_slow_routes_named(env, fixtures):  # noqa: F811
    data = load(fixtures, "advanced/scenario-N.json")
    att = attribution(env[0], run_scoped(env, data, "latency", {"page": True, "sli_id": _sli("latency")}))
    assert att["failure_mode"] == "latency" and att["verdict"] == "declined"
    assert any(u.startswith("availability is not affected") for u in att["unknowns"])
    assert not any("no failure above the baseline" in m for m in att["missing_evidence"])
    # the routes whose fast share fell, from the fixture's own histogram labels
    routes = {c["labels"]["route"] for c in data["counters"]
              if c["name"].endswith("_bucket") and c["labels"].get("route")}
    assert any(r in att["narrative"] for r in routes)
    assert "blast radius is limited to those routes" in att["narrative"]
    slow = next(r for r in att["ruled_out"] if r["description"].startswith("an availability failure"))
    assert slow["evidence"]


# ---------------------------------------------------------------- J: a scoped indicator
def _failing_group(data: dict) -> str:
    """The slice whose error counter rises, from the fixture's labels (the merchant in J)."""
    for c in data["counters"]:
        if c["labels"].get("outcome") == "error":
            v = [x for x in c["values"] if x is not None]
            if v and v[-1] > v[0]:
                return next(val for k, val in c["labels"].items() if k != "outcome")
    raise AssertionError("no failing slice in the fixture")


def test_J_attributes_the_limit_cut_by_mechanism_for_the_failing_slice(env, fixtures):  # noqa: F811
    data = load(fixtures, "advanced/scenario-J.json")
    group = _failing_group(data)
    att = attribution(env[0], run_scoped(env, data, "merchant", {"page": True, "sli_id": "merchant"}, group))
    assert att["verdict"] == "attributed" and att["failure_mode"] == "pool_overflow"
    cause = att["cause"]
    # the fixture's own record: the change that lowered a pool limit on the service payments-api calls
    callees = {c["labels"]["destination_service"] for c in data["counters"]
               if c["labels"].get("reporter") == "source" and c["labels"].get("destination_service")}
    lowered = [c for c in data["change_events"] if c.get("field") and "connectionPool" in c["field"]
               and any(x in (c.get("path") or "") for x in callees)
               and float(c["current"]) < float(c["previous"])]
    assert cause["field"] == lowered[-1]["field"] and cause["current"] == lowered[-1]["current"]
    assert any(group in u and "mechanism and timing" in u for u in att["unknowns"])
    # the recent innocent commit is ruled out explicitly, and so is the limit on a service it does not call
    newest = max((c for c in data["change_events"] if c.get("source") == "git"), key=lambda c: parse_ts(c["at"]))
    assert newest["sha"] != lowered[-1]["sha"]
    assert any("not called by" in r["reason"] for r in att["ruled_out"])


def test_a_service_wide_incident_keeps_the_latent_decline(env, fixtures):  # noqa: F811
    att = attribution(env[0], run_scoped(env, load(fixtures, "advanced/scenario-J.json"), "availability",
                                         {"page": True}))
    assert att["verdict"] == "declined"  # no slice fired: the service-wide comparison still decides


# ---------------------------------------------------------------- H: a value the upstream rejected
def test_H_names_the_remediation_whose_value_the_upstream_rejected(env, fixtures):  # noqa: F811
    data = load(fixtures, "scenario-H.compact.json")
    attempt = data["context"]["remediation_attempt"]
    att = attribution(env[0], run_scoped(env, data, "availability", {"page": True}))
    assert att["verdict"] == "attributed"
    cause = att["cause"]
    assert cause["source"] == "remediation" and cause["current"] == attempt["applied_value"]
    assert cause["object_ref"] == attempt["target"]
    assert any(e["kind"] == "log" and "rejected" in e["note"] for e in cause["evidence"])
    assert any("remediation that already ran" in u for u in att["unknowns"])


def test_a_remediation_attempt_is_ingested_as_the_change_it_undid(fixtures):  # noqa: F811
    data = load(fixtures, "scenario-H.compact.json")
    changes = normalise_changes(data, RUN)
    applied = next(c for c in changes if c["source"] == "remediation")
    undone = next(c for c in changes if c["source"] != "remediation" and c["field"] == applied["field"])
    assert applied["previous"] == undone["current"] and applied["current"] == undone["previous"]
    assert applied["change_record"] is None  # not an emergency record: intent is not assumed


def test_a_log_that_does_not_name_the_value_ties_nothing():
    t = parse_ts("2026-12-03T02:00:00+06:00")
    ch = ChangeEvent("CH-1", RUN, "git", t, None, None, "DestinationRule", "ledger-service",
                     "trafficPolicy.connectionPool.tcp.maxConnections", "200", "20", None, None, None,
                     "human", None, False, None, None, None, {})
    named = LogLine("L-1", RUN, t + timedelta(seconds=5), "ledger-service", "FATAL", "invalid maxConnections=20", None, {})
    other = LogLine("L-2", RUN, t + timedelta(seconds=5), "ledger-service", "FATAL", "invalid maxConnections=200", None, {})
    before = LogLine("L-3", RUN, t - timedelta(seconds=5), "ledger-service", "FATAL", "maxConnections=20", None, {})
    elsewhere = LogLine("L-4", RUN, t + timedelta(seconds=5), "kyc-service", "FATAL", "maxConnections=20", None, {})
    assert rejected_values([ch], [named]) == {"CH-1": "L-1"}
    assert rejected_values([ch], [other, before, elsewhere]) == {}


# ---------------------------------------------------------------- scope plumbing
def test_a_retry_reads_the_scope_from_the_incident_signature():
    s = scope_from(None, None, f"{RUN}:payments-api:merchant:M-9", "payments-api")
    assert s.kind == "merchant" and s.group == "M-9"
    assert not Scope(detail={"long_burn": 2.0, "threshold": 14.4}).firing
    assert Scope(detail={"long_burn": 20.0, "threshold": 14.4}).firing


def test_slice_onset_ignores_success_counters():
    from dataclasses import dataclass

    @dataclass
    class S:
        labels: dict
        samples: list

    @dataclass
    class P:
        value: float
        window_end: object

    t = parse_ts("2026-12-03T00:00:00+06:00")
    ok = S({"merchant": "M-9", "outcome": "success"}, [P(i, t + timedelta(minutes=i)) for i in range(5)])
    bad = S({"merchant": "M-9", "outcome": "error"}, [P(0, t), P(0, t + timedelta(minutes=1)), P(3, t + timedelta(minutes=2))])
    assert slice_onset([ok, bad], "M-9") == t + timedelta(minutes=2)
    assert slice_onset([ok], "M-9") is None


def test_store_changes_takes_the_whole_payload_with_its_context(tmp_path, fixtures):  # noqa: F811
    """What Milon's replay needs to pass for H: the records together with the fixture context."""
    from sardar.adapters.changes.ingest import store_changes
    from sardar.adapters.changes.sqlite import SqliteChangeSource
    from sardar.adapters.store.migrate import migrate

    db = tmp_path / "h.db"
    migrate(db)
    data = load(fixtures, "scenario-H.compact.json")
    run = ScenarioRun(RUN, "H", None, "corrected", parse_ts(data["window"]["start"]),
                      parse_ts(data["window"]["end"]), parse_ts(data["window"]["end"]))
    store_changes(run, {"config_revisions": data["config_revisions"], "context": data["context"]}, db_path=db)
    source = SqliteChangeSource(db, RUN)
    stored = source.list_changes(RUN, run.window_start - timedelta(days=7), run.window_end)
    assert any(c.source == "remediation" for c in stored)
    assert "remediation" in source.searched_sources()


def test_a_latency_incident_with_real_errors_keeps_the_error_finding(env, fixtures):  # noqa: F811
    """Observe may raise latency for a failing upstream (L); errors did rise, so the error finding stands."""
    att = attribution(env[0], run_scoped(env, load(fixtures, "advanced/scenario-L.json"), "latency",
                                         {"page": True, "sli_id": _sli("latency")}))
    assert att["verdict"] == "declined" and att["failure_mode"] != "latency"
    assert any("outside the mesh" in m for m in att["missing_evidence"])


def test_calibration_judges_the_incident_observe_raises(fixtures):  # noqa: F811
    """A calibration case runs Observe first, so a scoped incident is measured as a replay would see it."""
    from sardar.adapters.reasoning.calibrate import observed_anomaly, run_case
    from sardar.app.config import load_yaml

    path = fixtures / "advanced" / "scenario-J.json"
    data = load(fixtures, "advanced/scenario-J.json")
    start, end = parse_ts(data["window"]["start"]), parse_ts(data["window"]["end"])
    ctx = PipelineContext(run=ScenarioRun(RUN, "J", None, "corrected", start, end, end), incident=None, anomaly=None)
    raised = observed_anomaly(data, ctx)
    assert raised is not None and raised.detail.get("group") == _failing_group(data)
    result = run_case(path, "attribute", None, load_yaml("agent").get("attribution", {}))
    assert result.verdict == "attributed"
