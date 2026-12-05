"""Worker: dispatch, permanent vs retryable failures, heartbeat, run_pipeline end to end. Owner: Sagor."""

from __future__ import annotations

import threading
import time
from contextlib import nullcontext
from datetime import UTC, datetime

import pytest

from sardar.adapters.clock import FrozenClock
from sardar.adapters.store.migrate import migrate
from sardar.adapters.store.sqlite_store import SqliteStore
from sardar.app import deps
from sardar.app.deps import MissingRunCatalog, Services
from sardar.app.worker import BUILTIN_HANDLERS, Heartbeat, Worker
from sardar.domain.errors import NotFound, VersionConflict
from sardar.domain.incidents import IncidentCommandService
from sardar.domain.types import ScenarioRun

T0 = datetime(2026, 12, 3, 20, 5, tzinfo=UTC)


class Catalog:
    def __init__(self, *runs: ScenarioRun) -> None:
        self.runs = {r.id: r for r in runs}

    def get_run(self, run_id):
        return self.runs.get(run_id)


@pytest.fixture()
def svc(tmp_path) -> Services:
    db = tmp_path / "w.db"
    migrate(db)
    s = SqliteStore(db)
    cmd = IncidentCommandService(s, s, s, FrozenClock(T0))
    return Services(store=s, command=cmd, clock=FrozenClock(T0), run_catalog=MissingRunCatalog(),
                    span=lambda *a, **k: nullcontext())


def worker(svc, handlers, max_attempts=3) -> Worker:
    return Worker(svc, handlers, [], owner="w-test", max_attempts=max_attempts)


def test_success_marks_job_done(svc):
    seen = []
    svc.enqueue("ping", {"x": 1})
    assert worker(svc, {"ping": lambda p, s: seen.append(p)}).process_once()["result"] == "applied"
    assert seen == [{"x": 1}] and svc.store.queue_stats()["depth"] == 0


def test_domain_error_is_dead_lettered_at_once(svc):
    def bad(p, s):
        raise NotFound("Run RUN-9 not found", detail="x")

    jid = svc.enqueue("ping", {})
    assert worker(svc, {"ping": bad}).process_once()["result"] == "dead"
    assert "NOT_FOUND" in svc.store.job(jid)["last_error"]


def test_version_conflict_is_retried(svc):
    def racy(p, s):
        raise VersionConflict("changed", detail="")

    svc.enqueue("ping", {})
    assert worker(svc, {"ping": racy}).process_once()["result"] == "retry"


def test_heartbeat_written(svc):
    worker(svc, {}).tick_periodic()
    assert svc.store.last_beat("worker")["instance"] == "w-test"


def test_periodic_hook_failure_does_not_stop_worker(svc):
    def broken(s):
        raise RuntimeError("hook bug")

    w = Worker(svc, {}, [broken], owner="w-test")
    w.tick_periodic()  # no exception
    assert svc.store.last_beat("worker") is not None


def test_run_pipeline_unknown_run_is_reported_not_substituted(svc):
    jid = svc.enqueue("run_pipeline", {"run_id": "RUN-0404"})
    assert worker(svc, BUILTIN_HANDLERS).process_once()["result"] == "dead"
    assert "RUN-0404" in svc.store.job(jid)["last_error"]


def test_run_pipeline_with_placeholder_stages_ends_at_observe(svc, monkeypatch, tmp_path):
    """With the H0 stub ObserveStage (no anomaly) the chain ends at observe and opens nothing."""
    run = ScenarioRun(id="RUN-0001", scenario="any", seed=1, reading="corrected",
                      window_start=T0, window_end=T0, sim_now=T0)
    svc.run_catalog = Catalog(run)
    monkeypatch.setattr(deps, "pipeline_stage_names", lambda: ["collect", "observe"])
    svc.enqueue("run_pipeline", {"run_id": "RUN-0001"})
    assert worker(svc, BUILTIN_HANDLERS).process_once()["result"] == "applied"
    assert svc.command.views.list_incidents() == []


def test_heartbeat_keeps_beating_through_a_long_job(svc):
    """A slow job (an LLM call) must not look like a dead worker: the beat comes from its own thread."""
    started, release = threading.Event(), threading.Event()

    def slow(p, s):
        started.set()
        release.wait(5)

    svc.enqueue("slow", {})
    w = worker(svc, {"slow": slow})
    hb = Heartbeat(w, every=0.05, stall_after=60)
    t = threading.Thread(target=w.process_once)
    t.start()
    try:
        assert started.wait(5)
        first = None
        for _ in range(100):  # wait until the thread has written a beat that names the running job
            assert hb.beat_once()
            first = svc.store.last_beat("worker")
            if first["info"].get("job"):
                break
        assert first["info"]["job"]["topic"] == "slow"
    finally:
        release.set()
        t.join(5)
    assert hb.beat_once() and "job" not in svc.store.last_beat("worker")["info"]


def test_heartbeat_stops_when_the_main_loop_is_stuck_past_the_lease(svc):
    """A hung worker still trips the dead-man's switch: no progress for stall_after seconds, no beat."""
    w = worker(svc, {})
    hb = Heartbeat(w, every=1, stall_after=60)
    w.progress_at -= 61
    assert hb.beat_once() is False and svc.store.last_beat("worker") is None
    w.alive()
    assert hb.beat_once() is True and svc.store.last_beat("worker") is not None


def test_heartbeat_thread_starts_and_stops(svc):
    hb = Heartbeat(worker(svc, {}), every=0.02, stall_after=60)
    hb.start()
    try:
        for _ in range(250):
            if svc.store.last_beat("worker"):
                break
            time.sleep(0.01)
        assert svc.store.last_beat("worker") is not None
    finally:
        hb.stop()
    assert not hb._thread.is_alive()
