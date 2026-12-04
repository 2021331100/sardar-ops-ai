"""Worker: dispatch, permanent vs retryable failures, heartbeat, run_pipeline end to end. Owner: Sagor."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import UTC, datetime

import pytest

from sardar.adapters.clock import FrozenClock
from sardar.adapters.store.migrate import migrate
from sardar.adapters.store.sqlite_store import SqliteStore
from sardar.app import deps
from sardar.app.deps import MissingRunCatalog, Services
from sardar.app.worker import BUILTIN_HANDLERS, Worker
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
