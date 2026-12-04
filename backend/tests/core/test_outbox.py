"""Outbox job queue: lease, single claim under concurrency, retry, dead-letter. Owner: Sagor."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta

import pytest

from sardar.adapters.store.migrate import migrate
from sardar.adapters.store.sqlite_store import SqliteStore


@pytest.fixture()
def store(tmp_path) -> SqliteStore:
    db = tmp_path / "o.db"
    migrate(db)
    return SqliteStore(db)


def test_enqueue_claim_complete(store):
    jid = store.enqueue("run_pipeline", {"run_id": "RUN-0001"})
    job = store.claim_next(["run_pipeline"], "w1")
    assert job["id"] == jid and job["payload"] == {"run_id": "RUN-0001"} and job["attempts"] == 1
    assert store.claim_next(["run_pipeline"], "w2") is None  # leased
    assert store.complete_job(jid, "w1") is True
    assert store.queue_stats()["depth"] == 0


def test_same_job_id_is_one_job(store):
    store.enqueue("run_pipeline", {"run_id": "R"}, job_id="replay-R")
    store.enqueue("run_pipeline", {"run_id": "R"}, job_id="replay-R")
    assert store.queue_stats()["depth"] == 1


def test_expired_lease_is_taken_over_and_old_owner_cannot_complete(store):
    jid = store.enqueue("verify", {})
    now = datetime.now(UTC)
    store.claim_next(["verify"], "crashed", lease_seconds=1, now=now)
    taken = store.claim_next(["verify"], "w2", now=now + timedelta(seconds=5))
    assert taken["id"] == jid and taken["attempts"] == 2
    assert store.complete_job(jid, "crashed") is False
    assert store.complete_job(jid, "w2") is True


def test_unhandled_topic_is_not_claimed(store):
    store.enqueue("execute_action", {})
    assert store.claim_next(["run_pipeline"], "w1") is None
    assert store.queue_stats()["by_topic"] == {"execute_action": 1}


def test_retry_then_dead_letter(store):
    jid = store.enqueue("run_pipeline", {})
    now = datetime.now(UTC)
    for attempt in range(1, 4):
        store.claim_next(["run_pipeline"], "w", now=now + timedelta(seconds=10 * attempt))
        result = store.fail_job(jid, "w", "boom", max_attempts=3, now=now + timedelta(seconds=10 * attempt))
        assert result == ("dead" if attempt == 3 else "retry")
    assert store.job(jid)["last_error"].startswith("dead-letter after 3 attempts")
    assert store.queue_stats()["dead_letters"] == 1
    assert store.claim_next(["run_pipeline"], "w", now=now + timedelta(hours=1)) is None


def test_concurrent_workers_claim_each_job_once(store):
    ids = {store.enqueue("run_pipeline", {"n": i}) for i in range(30)}
    claimed: list[str] = []
    lock = threading.Lock()

    def work(owner: str) -> None:
        while (job := store.claim_next(["run_pipeline"], owner)) is not None:
            with lock:
                claimed.append(job["id"])
            store.complete_job(job["id"], owner)

    threads = [threading.Thread(target=work, args=(f"w{i}",)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(claimed) == sorted(ids)  # every job exactly once


def test_outbox_written_in_same_transaction_as_state_change(store):
    """A job added with append() exists iff the event exists (transactional outbox)."""
    from sardar.domain.events import DomainEvent

    ev = DomainEvent(id="EVT-000001", seq=None, entity_id="X-1", entity_type="platform", type="alert_fired",
                     actor="a", role="agent", ts=datetime.now(UTC), payload={}, correlation_id=None)
    store.append([ev], outbox=[{"topic": "verify", "payload": {"x": 1}}])
    job = store.claim_next(["verify"], "w")
    assert job["event_id"] == "EVT-000001"


def _platform_event(eid: str):
    from sardar.domain.events import DomainEvent

    return DomainEvent(id=eid, seq=None, entity_id="RUN-0001", entity_type="platform", type="scenario_replayed",
                       actor="system", role="system", ts=datetime.now(UTC), payload={"run_id": "RUN-0001"},
                       correlation_id=None)


def test_append_on_shares_the_callers_transaction(store):
    """append_on writes events + outbox on the caller's connection: commit keeps both, rollback drops both."""
    from sardar.adapters.store.migrate import connect

    job = [{"id": "replay-RUN-0001", "topic": "run_pipeline", "payload": {"run_id": "RUN-0001"}}]
    conn = connect(store.db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        store.append_on(conn, [_platform_event("EVT-rolled-back")], job)
        conn.execute("ROLLBACK")
        assert store.load("RUN-0001") == [] and store.queue_stats()["depth"] == 0

        conn.execute("BEGIN IMMEDIATE")
        store.append_on(conn, [_platform_event("EVT-kept")], job)
        conn.execute("COMMIT")
    finally:
        conn.close()
    assert [e.id for e in store.load("RUN-0001")] == ["EVT-kept"]
    claimed = store.claim_next(["run_pipeline"], "w1")
    assert claimed["id"] == "replay-RUN-0001" and claimed["payload"] == {"run_id": "RUN-0001"}
