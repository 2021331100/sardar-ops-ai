"""Regression tests for the omi/agent review (owner: Omi).

Each test pins one finding: the baseline comparison, a review that fails after its
correction was written, a learned exclusion that must not leave the old explanation,
plan digests that ignore per-call nonces, service-scoped rules written differently, a bad
stored rule, and live answers cut at a limit.
"""

from __future__ import annotations

import dataclasses

import httpx
import pytest
from test_learn import SRE, env, run_incident, scenario_A  # noqa: F401
from test_live_adapters import RUN, T0, T1

from sardar.adapters.logs.loki import LIMIT as LOKI_LIMIT
from sardar.adapters.logs.loki import LokiLogQuery
from sardar.adapters.reasoning.learning_store import LearningStore
from sardar.adapters.traces.tempo import LIMIT as TEMPO_LIMIT
from sardar.adapters.traces.tempo import TempoTraceQuery
from sardar.domain.agent.guardrails import AgentBudget
from sardar.domain.agent.loop import proposal_key
from sardar.domain.attribution.profile import profile_from_counters
from sardar.domain.learn.rules import LearnedRule, apply_learning

# ---------------------------------------------------------------- baseline


def _counter(
    code: str, flags: str, per_step: float, points: int, jump_at: int | None = None, after: float = 0.0
):
    values, total = [], 0.0
    for i in range(points):
        total += after if jump_at is not None and i >= jump_at else per_step
        values.append(total)
    return {
        "name": "istio_requests_total",
        "labels": {
            "response_code": code,
            "response_flags": flags,
            "reporter": "source",
            "destination_service": "ledger-service",
        },
        "values": values,
    }


def test_a_rise_from_5_to_8_percent_is_elevated():
    # 95/5 per step before the window, 92/8 in it: not 2x the baseline, but a real failure
    points, window = 600, 60
    series = [
        _counter("200", "-", 95, points, points - window, 92),
        _counter("503", "UO", 5, points, points - window, 8),
    ]
    prof = profile_from_counters(series, window)
    assert prof.baseline_rate == pytest.approx(0.05, abs=1e-3)
    assert prof.window_rate == pytest.approx(0.08, abs=1e-3)
    assert prof.elevated() is True


def test_no_rise_is_not_elevated():
    points, window = 600, 60
    series = [_counter("200", "-", 9997, points), _counter("503", "UO", 3, points)]
    assert profile_from_counters(series, window).elevated() is False


def test_window_and_baseline_are_over_the_same_series():
    # a series too short for a baseline (a pod that appeared in the window) must not dilute one side only
    points, window = 600, 60
    long_ok, long_bad = _counter("200", "-", 95, points), _counter("503", "UO", 5, points)
    new_pod_ok = _counter("200", "-", 10_000, window + 1)
    prof = profile_from_counters([long_ok, long_bad, new_pod_ok], window)
    assert prof.window_rate == pytest.approx(prof.baseline_rate, abs=1e-6)
    assert prof.elevated() is False


# ---------------------------------------------------------------- review atomicity


def test_a_review_that_fails_after_writing_leaves_no_correction(env, scenario_A, monkeypatch):  # noqa: F811
    client, svc, repo, learning = env
    inc = run_incident(svc, repo, learning, scenario_A, "RUN-0001", "payments-api")

    def boom(*_a, **_k):
        raise RuntimeError("the incident moved on")

    monkeypatch.setattr(type(svc), "record", boom)
    rule = {"kind": "exclude_object", "object_ref": "DestinationRule/ledger-service"}
    with pytest.raises(RuntimeError):
        client.post(
            f"/api/incidents/{inc}/attribution",
            headers=SRE,
            json={"action": "confirm", "rationale": "checked", "rule": rule},
        )
    assert learning.corrections() == [] and learning.rules() == []


def test_ids_stay_unique_after_a_deleted_correction(tmp_path):
    from datetime import UTC, datetime

    from sardar.adapters.store.migrate import migrate

    migrate(tmp_path / "ids.db")
    store = LearningStore(tmp_path / "ids.db")
    add = dict(
        incident_id="INC-1",
        kind="confirm",
        actor="a",
        role="sre",
        before={},
        after={},
        rationale="r",
        rule=None,
        at=datetime(2026, 12, 4, tzinfo=UTC),
    )
    first, second = store.add_correction(**add), store.add_correction(**add)
    store.delete_correction(first)
    third = store.add_correction(**add)
    assert len({first, second, third}) == 3 and third not in (second,)


# ---------------------------------------------------------------- learned rules


def test_an_excluded_cause_takes_its_intent_and_narrative_with_it(env, scenario_A):  # noqa: F811
    client, svc, repo, learning = env
    inc = run_incident(svc, repo, learning, scenario_A, "RUN-0001", "payments-api")
    from sardar.app.routers.attribution import _current

    stored = _current(inc)[1]
    obj = stored.cause.object_ref
    before = dataclasses.replace(
        stored, intent="deliberate_mitigation", intent_reason="planned", narrative=f"{obj} caused it"
    )
    rule = LearnedRule.from_dict("COR-0009", "not on the path", {"kind": "exclude_object", "object_ref": obj})
    after, applied = apply_learning(before, [rule], {}, "payments-api")
    assert after.verdict == "declined" and after.cause is None and applied
    assert after.intent is None and after.intent_reason is None
    assert "COR-0009" in after.narrative and "caused it" not in after.narrative


@pytest.mark.parametrize(
    "written", ["Payments-API", "payments-api.payments.svc.cluster.local", " payments-api "]
)
def test_a_service_scoped_rule_matches_however_the_name_is_written(env, scenario_A, written):  # noqa: F811
    client, svc, repo, learning = env
    inc = run_incident(svc, repo, learning, scenario_A, "RUN-0001", "payments-api")
    from sardar.app.routers.attribution import _current

    stored = _current(inc)[1]
    obj = stored.cause.object_ref
    rule = LearnedRule.from_dict(
        "COR-0001", "r", {"kind": "exclude_object", "object_ref": obj, "service": written}
    )
    after, applied = apply_learning(stored, [rule], {}, "payments-api")
    assert applied and after.cause is None


def test_a_bad_stored_rule_is_skipped_and_reported(env):  # noqa: F811
    _client, _svc, _repo, learning = env
    import sqlite3
    from datetime import UTC, datetime

    good = learning.add_correction(
        incident_id="INC-1",
        kind="confirm",
        actor="a",
        role="sre",
        before={},
        after={},
        rationale="r",
        rule={"kind": "exclude_object", "object_ref": "X/y"},
        at=datetime(2026, 12, 4, tzinfo=UTC),
    )
    bad = learning.add_correction(
        incident_id="INC-1",
        kind="confirm",
        actor="a",
        role="sre",
        before={},
        after={},
        rationale="r",
        rule={"kind": "exclude_object", "object_ref": "X/z"},
        at=datetime(2026, 12, 4, tzinfo=UTC),
    )
    with sqlite3.connect(learning.db_path) as conn:  # a rule that no longer validates (schema moved on)
        conn.execute("UPDATE corrections SET rule_json = ? WHERE id = ?", ('{"kind": "retired_kind"}', bad))
    assert [r.correction_id for r in learning.rules()] == [good]
    assert any(bad in p for p in learning.rule_problems())


# ---------------------------------------------------------------- plan digest


def test_a_fresh_idempotency_key_does_not_make_a_repeat_new():
    plan = {"action": "rollback", "target": "DestinationRule/ledger-service", "ladder_level": "L2"}
    keys = {
        proposal_key("propose_plan", {**plan, "idempotency_key": f"k-{i}", "evidence": [f"LOG-{i}"]})
        for i in range(5)
    }
    assert len(keys) == 1
    budget = AgentBudget(10, 10, 10_000, 60, max_identical_plans=2)
    from sardar.domain.agent.loop import plan_substance

    breaches = [
        budget.record_plan(plan_substance("propose_plan", {**plan, "idempotency_key": f"k-{i}"}))
        for i in range(3)
    ]
    assert breaches[-1] is not None and breaches[-1].guard == "max_identical_plans"
    other = proposal_key("propose_plan", {**plan, "ladder_level": "L3", "idempotency_key": "k-9"})
    assert other not in keys


# ---------------------------------------------------------------- live limits


def test_loki_reads_newest_first_and_says_when_it_was_cut():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["direction"] = request.url.params["direction"]
        values = [[str(1_796_000_000_000_000_000 + i), "line"] for i in range(LOKI_LIMIT)]
        return httpx.Response(
            200, json={"data": {"result": [{"stream": {"service_name": "payments-api"}, "values": values}]}}
        )

    loki = LokiLogQuery("http://loki:3100", client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert len(loki.search(RUN, T0, T1)) == LOKI_LIMIT
    assert seen["direction"] == "backward"
    assert loki.limit_note and "newest" in loki.describe_query()


def test_tempo_searches_failing_traces_first():
    queries = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/search":
            q = request.url.params["q"]
            queries.append(q)
            ids = ["a" * 32] if "error" in q else ["a" * 32, "b" * 32]
            return httpx.Response(200, json={"traces": [{"traceID": t} for t in ids]})
        return httpx.Response(200, json={"batches": []})

    tempo = TempoTraceQuery("http://tempo:3200", client=httpx.Client(transport=httpx.MockTransport(handler)))
    tempo.search(RUN, T0, T1)
    assert "status = error" in queries[0] and queries[1] == "{ }"
    assert tempo.limit_note is None and TEMPO_LIMIT >= 100


# ---------------------------------------------------------------- live clients, corrections paging


def test_live_adapters_reuse_one_http_client_per_backend(monkeypatch):
    from sardar.adapters.reasoning import wiring

    monkeypatch.setattr(wiring, "load_yaml", lambda name: {"ports": {"logs": "loki", "traces": "tempo"}})
    monkeypatch.setattr(wiring, "_HTTP_CLIENTS", {})
    monkeypatch.delenv("LOKI_URL", raising=False)
    monkeypatch.delenv("TEMPO_URL", raising=False)

    class Repo:
        logs = traces = None

    first = wiring.live_evidence(Repo())
    second = wiring.live_evidence(Repo())
    # adapters are made per call, but each backend keeps one pooled client for the process
    assert first[0].client is second[0].client and first[1].client is second[1].client
    assert first[0].client is not first[1].client
    assert len(wiring._HTTP_CLIENTS) == 2


def test_corrections_paging_stops_when_the_cursor_does_not_move(monkeypatch):
    from types import SimpleNamespace

    from sardar.app.routers import learn
    from sardar.domain.events import EventType

    calls = []

    class StuckStore:  # no events_since, and every page ends on a seq of None
        def stream(self, after_seq, limit):
            calls.append(after_seq)
            if len(calls) > 3:
                raise AssertionError("paging did not stop")
            return [SimpleNamespace(type=EventType.LEARNING_APPLIED, seq=None, payload={}, entity_id="INC-1")]

    monkeypatch.setattr(learn, "store", lambda: StuckStore())
    assert len(learn._learning_events()) == 1
    assert calls == [0]
