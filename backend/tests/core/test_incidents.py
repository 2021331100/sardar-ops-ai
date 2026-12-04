"""Event store, projection and IncidentCommandService (statement §8, §9). Owner: Sagor."""

from __future__ import annotations

import sqlite3
import threading
import time
from datetime import UTC, datetime

import pytest

from sardar.adapters.clock import FrozenClock
from sardar.adapters.store.migrate import migrate
from sardar.adapters.store.sqlite_store import SqliteStore
from sardar.domain.codec import to_jsonable
from sardar.domain.errors import (
    InvalidTransition,
    NotFound,
    ValidationFailed,
    VerificationMissing,
    VersionConflict,
)
from sardar.domain.events import DomainEvent
from sardar.domain.events import EventType as E
from sardar.domain.incidents import IncidentCommandService
from sardar.domain.types import Anomaly, Severity, Status

T0 = datetime(2026, 12, 4, 2, 5, tzinfo=UTC)


def anomaly(signature: str = "availability:ledger-service", service: str = "ledger-service") -> Anomaly:
    return Anomaly(
        run_id="RUN-0001", service=service, kind="availability", signature=signature,
        detected_at=T0, sli=None, detail={"note": "test"},
    )


@pytest.fixture()
def store(tmp_path) -> SqliteStore:
    db = tmp_path / "t.db"
    migrate(db)
    return SqliteStore(db)


@pytest.fixture()
def svc(store) -> IncidentCommandService:
    return IncidentCommandService(store, store, store, FrozenClock(T0))


def types_of(store: SqliteStore, entity_id: str) -> list[str]:
    return [e.type for e in store.load(entity_id)]


def drive_to_verifying(svc: IncidentCommandService, incident_id: str) -> None:
    for to in (Status.ATTRIBUTING, Status.ATTRIBUTED, Status.PLANNING, Status.EXECUTING, Status.VERIFYING):
        svc.transition(incident_id, to, f"to {to.value}", "auto-agent", "agent")


def verify(svc: IncidentCommandService, incident_id: str, recovered: bool = True) -> None:
    v = {
        "incident_id": incident_id, "cause_removed": True, "symptom_resolved": recovered, "hold_seconds": 300,
        "sli_before": 0.95, "sli_after": 0.9995, "recovered": recovered, "note": "held", "recorded_at": T0,
    }
    svc.record(incident_id, E.RECOVERY_VERIFIED, "auto-agent", "agent", v)


# ------------------------------------------------------------------ store

def test_ids_have_contract_format_and_increase(store):
    assert [store.next_id("incident") for _ in range(2)] == ["INC-0001", "INC-0002"]
    assert store.next_id("event") == "EVT-000001"
    assert store.next_id("plan") == "PLAN-0001"


def test_append_checks_expected_version_and_writes_nothing_on_conflict(store):
    e = DomainEvent("EVT-000001", None, "PLAN-0001", "plan", E.PLAN_PROPOSED, "a", "agent", T0, {}, None)
    store.append([e], outbox=[{"topic": "t", "payload": {}}], expected_version=0)
    e2 = DomainEvent("EVT-000002", None, "PLAN-0001", "plan", E.PLAN_EDITED, "a", "agent", T0, {}, None)
    with pytest.raises(VersionConflict):
        store.append([e2], outbox=[{"topic": "t2", "payload": {}}], expected_version=0)
    assert types_of(store, "PLAN-0001") == [E.PLAN_PROPOSED]
    import sqlite3

    conn = sqlite3.connect(store.db_path)
    assert [r[0] for r in conn.execute("SELECT topic FROM outbox")] == ["t"]  # outbox in the same transaction


def test_stream_is_ordered_and_paged(store):
    for i in range(1, 4):
        store.append([DomainEvent(f"EVT-00000{i}", None, "X", "platform", E.ALERT_FIRED, "s", "agent", T0, {}, None)])
    seqs = [e.seq for e in store.stream()]
    assert seqs == sorted(seqs) and len(seqs) == 3
    assert [e.seq for e in store.stream(after_seq=seqs[0], limit=1)] == [seqs[1]]


def test_healthy(store, tmp_path):
    assert store.healthy()
    assert not SqliteStore(tmp_path / "missing" / "nope.db").healthy()


def _hold_lock(db_path, seconds: float | None = None):
    holder = sqlite3.connect(str(db_path), isolation_level=None, check_same_thread=False)
    holder.execute("BEGIN IMMEDIATE")
    if seconds is not None:
        def release():
            time.sleep(seconds)
            holder.execute("ROLLBACK")
            holder.close()
        threading.Thread(target=release, daemon=True).start()
    return holder


def test_healthy_waits_out_a_busy_writer(store):
    # the worker or a replay holds the write lock for a second or two under load: still writable
    _hold_lock(store.db_path, seconds=1.5)
    started = time.monotonic()
    assert store.healthy()
    assert time.monotonic() - started >= 1.0


def test_healthy_fails_closed_on_a_held_lock_and_recovers_at_once(store, monkeypatch):
    import sardar.adapters.store.sqlite_store as mod

    monkeypatch.setattr(mod, "PROBE_WAIT_MS", 300)
    holder = _hold_lock(store.db_path)
    try:
        assert not store.healthy()                 # full probe: waits, then refuses
        started = time.monotonic()
        assert not store.healthy()                 # recheck: no wait while the lock stays held
        assert time.monotonic() - started < 0.2
    finally:
        holder.execute("ROLLBACK")
        holder.close()
    assert store.healthy()                         # released: writable on the next call


# ------------------------------------------------------------------ open / dedup / recurrence

def test_open_writes_incident_detected(svc, store):
    inc = svc.open(anomaly(), "auto-agent")
    assert inc.id == "INC-0001" and inc.status is Status.DETECTED and inc.version == 1
    assert inc.severity is Severity.UNATTRIBUTED and inc.opened_at == T0
    assert types_of(store, inc.id) == [E.INCIDENT_DETECTED]


def test_same_signature_joins_open_incident(svc, store):
    first = svc.open(anomaly(), "auto-agent")
    second = svc.open(anomaly(), "auto-agent")
    assert second.id == first.id
    assert types_of(store, first.id) == [E.INCIDENT_DETECTED, E.OBSERVATION_ADDED]


def test_similar_entity_is_a_separate_incident(svc):
    a = svc.open(anomaly("availability:fx-rates-service", "fx-rates-service"), "auto-agent")
    b = svc.open(anomaly("availability:fx-rates-cache", "fx-rates-cache"), "auto-agent")
    assert a.id != b.id


def test_recurrence_after_resolve_is_new_linked_incident(svc, store):
    first = svc.open(anomaly(), "auto-agent")
    drive_to_verifying(svc, first.id)
    verify(svc, first.id)
    svc.transition(first.id, Status.RESOLVED, "recovered", "sre-demo", "sre", {"closure": {"budget_consumed": 0.1}})
    again = svc.open(anomaly(), "auto-agent")
    assert again.id != first.id and again.recurrence_of == first.id
    assert svc.get(first.id).status is Status.RESOLVED  # previous history preserved


# ------------------------------------------------------------------ transitions

def test_transition_writes_status_changed_with_from_to_reason(svc, store):
    inc = svc.open(anomaly(), "auto-agent")
    out = svc.transition(inc.id, Status.ATTRIBUTING, "correlating", "auto-agent", "agent")
    assert out.status is Status.ATTRIBUTING and out.version == 2
    last = store.load(inc.id)[-1]
    assert last.type == E.STATUS_CHANGED
    assert last.payload == {"from": "DETECTED", "to": "ATTRIBUTING", "reason": "correlating"}
    assert (last.actor, last.role) == ("auto-agent", "agent")


def test_invalid_transition_keeps_state_and_writes_nothing(svc, store):
    inc = svc.open(anomaly(), "auto-agent")
    with pytest.raises(InvalidTransition) as err:
        svc.transition(inc.id, Status.EXECUTING, "skip ahead", "auto-agent", "agent")
    assert "DETECTED" in err.value.detail
    assert svc.get(inc.id).status is Status.DETECTED
    assert types_of(store, inc.id) == [E.INCIDENT_DETECTED]


def test_resolved_requires_verification_and_closure(svc, store):
    inc = svc.open(anomaly(), "auto-agent")
    drive_to_verifying(svc, inc.id)
    with pytest.raises(VerificationMissing):
        svc.transition(inc.id, Status.RESOLVED, "close", "sre-demo", "sre", {"closure": {"x": 1}})
    verify(svc, inc.id, recovered=False)
    with pytest.raises(VerificationMissing):  # a verification that did not recover does not count
        svc.transition(inc.id, Status.RESOLVED, "close", "sre-demo", "sre", {"closure": {"x": 1}})
    verify(svc, inc.id)
    with pytest.raises(VerificationMissing):  # closure record missing
        svc.transition(inc.id, Status.RESOLVED, "close", "sre-demo", "sre")
    out = svc.transition(inc.id, Status.RESOLVED, "close", "sre-demo", "sre", {"closure": {"budget_consumed": 0.2}})
    assert out.status is Status.RESOLVED and out.closed_at == T0


def test_reopen_preserves_closure_and_returns_to_attributing(svc, store):
    inc = svc.open(anomaly(), "auto-agent")
    drive_to_verifying(svc, inc.id)
    verify(svc, inc.id)
    svc.transition(inc.id, Status.RESOLVED, "close", "sre-demo", "sre", {"closure": {"budget_consumed": 0.2}})
    out = svc.reopen(inc.id, "error rate back after 20 min", "sre-demo", "sre")
    assert out.status is Status.ATTRIBUTING and out.closed_at is None and out.verification is None
    events = store.load(inc.id)
    assert [e.type for e in events[-2:]] == [E.INCIDENT_REOPENED, E.STATUS_CHANGED]
    reopened = events[-2].payload
    assert reopened["reason"] == "error rate back after 20 min"
    assert reopened["previous_closure"]["verification"]["recovered"] is True
    assert any(e.payload.get("to") == "RESOLVED" for e in events)  # earlier resolution entry still there


def test_reopen_only_from_resolved(svc):
    inc = svc.open(anomaly(), "auto-agent")
    with pytest.raises(InvalidTransition):
        svc.reopen(inc.id, "why", "sre-demo", "sre")


def test_unknown_id_is_not_found_never_substituted(svc):
    svc.open(anomaly(), "auto-agent")
    with pytest.raises(NotFound) as err:
        svc.get("INC-001")
    assert "INC-001" in err.value.message


def test_record_rejects_reserved_and_unknown_types(svc):
    inc = svc.open(anomaly(), "auto-agent")
    for bad in (E.STATUS_CHANGED, E.INCIDENT_DETECTED, "made_up_event"):
        with pytest.raises(ValidationFailed):
            svc.record(inc.id, bad, "x", "agent", {})
    with pytest.raises(ValidationFailed):
        svc.record(inc.id, E.AGENT_STEP, "x", "hacker", {})


def test_stale_version_is_refused(svc, store):
    inc = svc.open(anomaly(), "auto-agent")
    stale = DomainEvent("EVT-999999", None, inc.id, "incident", E.AGENT_STEP, "x", "agent", T0, {}, inc.id)
    svc.transition(inc.id, Status.ATTRIBUTING, "go", "auto-agent", "agent")
    with pytest.raises(VersionConflict):
        store.append([stale], expected_version=inc.version)


# ------------------------------------------------------------------ projection

def test_projection_folds_other_owners_events(svc):
    inc = svc.open(anomaly(), "auto-agent")
    svc.record(inc.id, E.SEVERITY_CHANGED, "auto-agent", "agent", {"from": "UNATTRIBUTED", "to": "SEV-1", "reason": "page burn 14.4x"})
    svc.record(inc.id, E.PLAN_PROPOSED, "auto-agent", "agent", {"id": "PLAN-0001"})
    out = svc.get(inc.id)
    assert out.severity is Severity.SEV_1 and out.severity_reason == "page burn 14.4x"
    assert out.plan_ids == ["PLAN-0001"]


def test_rebuild_equals_live_view(svc, store):
    a = svc.open(anomaly(), "auto-agent")
    drive_to_verifying(svc, a.id)
    verify(svc, a.id)
    svc.transition(a.id, Status.RESOLVED, "close", "sre-demo", "sre", {"closure": {"budget_consumed": 0.2}})
    b = svc.open(anomaly("latency:fx-rates-service", "fx-rates-service"), "auto-agent")
    svc.change_severity(b.id, Severity.SEV_2, "canary only", "sre-demo", "sre")
    live = [to_jsonable(i) for i in store.list_incidents()]
    assert store.rebuild_projections() == 2
    assert [to_jsonable(i) for i in store.list_incidents()] == live


def test_survives_restart(store, svc):
    inc = svc.open(anomaly(), "auto-agent")
    svc.transition(inc.id, Status.ATTRIBUTING, "go", "auto-agent", "agent")
    fresh = SqliteStore(store.db_path)  # new process, same file
    assert fresh.get_incident(inc.id).status is Status.ATTRIBUTING
    assert len(fresh.load(inc.id)) == 2
