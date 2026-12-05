"""Chaos drills with real processes (statement §14A, R17). Owner: Sagor.

1. A worker is SIGKILLed in the middle of a job. After its lease runs out a new worker takes the job over,
   the job finishes, and its side effect exists exactly once (the effect is keyed by the job id).
2. While the worker is dead the API keeps answering: /health 200, /ready 200 with "worker" in `degraded`.
3. When the store cannot take a write lock, /ready stays 200 but reports read_only, and every write
   endpoint refuses with DEGRADED_READ_ONLY (fail-closed, §14C).
4. Statement §19: worker, Collector and LLM adapter all fail during one incident (scenario A). The model and
   Prometheus are unreachable, so attribution falls back to rules and the SLI to the stored samples, both
   labelled degraded. The worker dies after applying the approved action but before acknowledging the job;
   the job runs again after its lease and the action is replayed, not applied twice.
"""

from __future__ import annotations

import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from sardar.adapters.store.migrate import migrate
from sardar.adapters.store.sqlite_store import SqliteStore
from sardar.app import deps
from sardar.app.config import settings

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
DEAD = "http://127.0.0.1:9"  # nothing listens here: connection refused at once

JOB_MODULE = '''
"""Chaos job: apply a keyed effect, then hang on the first attempt so the test can kill the worker."""
import sqlite3, time
from pathlib import Path

def apply_effect(payload, svc):
    effects = sqlite3.connect(payload["effects_db"])
    with effects:
        effects.execute("CREATE TABLE IF NOT EXISTS effects(key TEXT PRIMARY KEY, n INTEGER)")
        # idempotent: the same key applied twice is still one effect
        effects.execute("INSERT INTO effects(key, n) VALUES (?, 1) ON CONFLICT(key) DO NOTHING", (payload["key"],))
    effects.close()
    marker = Path(payload["marker"])
    if not marker.exists():
        marker.write_text("first attempt reached the effect")
        time.sleep(120)  # killed here

JOB_HANDLERS = {"chaos_effect": apply_effect}
'''


def _wait(pred, timeout: float, what: str) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return
        time.sleep(0.1)
    raise AssertionError(f"timed out after {timeout}s waiting for {what}")


@pytest.fixture()
def env(tmp_path, monkeypatch):
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "adapters.yaml").write_text(textwrap.dedent("""
        fixtures: {reading: corrected}
        worker:
          poll_seconds: 0.1
          heartbeat_seconds: 0.5
          lease_seconds: 2
          max_attempts: 5
          job_modules: [chaos_jobs]
    """))
    mods = tmp_path / "mods"
    mods.mkdir()
    (mods / "chaos_jobs.py").write_text(JOB_MODULE)
    db = tmp_path / "chaos.db"
    migrate(db)
    monkeypatch.setenv("SARDAR_DB", str(db))
    monkeypatch.setenv("SARDAR_CONFIG_DIR", str(cfg))
    settings.cache_clear()
    deps._stores.clear()
    yield {
        "db": db,
        "tmp": tmp_path,
        "env": {**os.environ, "PYTHONPATH": os.pathsep.join([str(BACKEND / "src"), str(mods)]),
                "SARDAR_DB": str(db), "SARDAR_CONFIG_DIR": str(cfg)},
    }
    settings.cache_clear()
    deps._stores.clear()


def _spawn_worker(env: dict) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-m", "sardar.app.worker"], env=env["env"],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def _stop(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def test_worker_killed_mid_job_effect_applies_once(env):
    store = SqliteStore(env["db"])
    effects_db, marker = env["tmp"] / "effects.db", env["tmp"] / "first.marker"
    job_id = store.enqueue("chaos_effect", {"key": "ACT-0001", "effects_db": str(effects_db), "marker": str(marker)})

    first = _spawn_worker(env)
    try:
        _wait(marker.exists, 20, "the first worker to reach the effect")
        first.kill()  # SIGKILL on POSIX, TerminateProcess on Windows: no cleanup, no lease release
        first.wait(timeout=5)
        assert store.job(job_id)["dispatched_at"] is None, "a killed worker must not complete the job"

        # API stays up while the worker is dead (§14A); readiness reports it as degraded, not unready.
        from sardar.app.main import create_app
        client = TestClient(create_app())
        _wait(lambda: "worker" in client.get("/api/ready").json()["degraded"], 10, "worker to be reported stale")
        assert client.get("/api/health").status_code == 200
        ready = client.get("/api/ready")
        assert ready.status_code == 200 and ready.json()["ready"] is True
        assert client.get("/api/incidents").status_code == 200

        second = _spawn_worker(env)
        try:
            _wait(lambda: store.job(job_id)["dispatched_at"] is not None, 20, "the restarted worker to finish")
        finally:
            _stop(second)
    finally:
        _stop(first)

    job = store.job(job_id)
    assert job["attempts"] == 2 and job["last_error"] is None
    conn = sqlite3.connect(effects_db)
    assert conn.execute("SELECT COUNT(*) FROM effects WHERE key = 'ACT-0001'").fetchone()[0] == 1
    conn.close()


def test_store_lock_turns_writes_off_reads_on(env):
    from sardar.app.main import create_app

    client = TestClient(create_app())
    assert client.get("/api/ready").json()["read_only"] is False

    holder = sqlite3.connect(env["db"], isolation_level=None)
    holder.execute("BEGIN IMMEDIATE")  # another process holds the write lock
    try:
        ready = client.get("/api/ready")
        assert ready.status_code == 200
        body = ready.json()
        assert body["read_only"] is True and "store_read_only" in body["degraded"]
        assert client.get("/api/incidents").status_code == 200  # reads still work

        r = client.post("/api/incidents/INC-0001/reopen", json={"reason": "drill"},
                        headers={"X-Role": "sre", "X-Actor": "sre-demo"})
        assert r.status_code == 503 and r.json()["error"] == "DEGRADED_READ_ONLY"
        status = client.get("/api/platform/status").json()
        assert status["read_only"] is True
    finally:
        holder.execute("ROLLBACK")
        holder.close()

    assert client.get("/api/ready").json()["read_only"] is False


def test_missing_migrations_make_instance_unready(tmp_path, monkeypatch):
    from sardar.app.main import create_app

    monkeypatch.setenv("SARDAR_DB", str(tmp_path / "empty.db"))
    settings.cache_clear()
    deps._stores.clear()
    try:
        r = TestClient(create_app()).get("/api/ready")
        assert r.status_code == 503 and r.json()["ready"] is False
    finally:
        settings.cache_clear()
        deps._stores.clear()


@pytest.fixture()
def pack(tmp_path, monkeypatch):
    if not (REPO / "pset_final" / "fixtures").exists():
        pytest.skip("organizer pack not cloned")
    cfg = tmp_path / "config"
    shutil.copytree(REPO / "config", cfg)
    doc = yaml.safe_load((cfg / "adapters.yaml").read_text())
    doc["ports"].update(reasoning="llm", metrics="prometheus")
    doc["worker"]["lease_seconds"] = 0.5
    (cfg / "adapters.yaml").write_text(yaml.safe_dump(doc, sort_keys=False))
    monkeypatch.setenv("SARDAR_CONFIG_DIR", str(cfg))
    monkeypatch.setenv("SARDAR_DB", str(tmp_path / "chaos-pack.db"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-chaos-drill")  # a key, so the llm adapter really calls out
    monkeypatch.setenv("ANTHROPIC_BASE_URL", DEAD)                  # ... and the model is down
    monkeypatch.setenv("SARDAR_PROMETHEUS_URL", DEAD)               # ... and so is the Collector's backend
    settings.cache_clear()
    deps._stores.clear()
    migrate(settings().db_path)
    yield
    settings.cache_clear()
    deps._stores.clear()


def test_worker_collector_and_llm_fail_mid_incident_no_action_lost_or_duplicated(pack):
    from sardar.app.main import create_app
    from sardar.app.worker import BUILTIN_HANDLERS, Worker

    sre = {"X-Role": "sre", "X-Actor": "sre-chaos"}
    client = TestClient(create_app(background=False))
    svc = deps.services()
    extra, _ = deps.extra_job_handlers()
    handlers = {**BUILTIN_HANDLERS, **extra}

    def drain(owner: str) -> None:
        w = Worker(svc, handlers, [], owner=owner, lease_seconds=0.5)
        for _ in range(30):
            if w.process_once() is None:
                return
        raise AssertionError("queue did not drain")

    run_id = client.post("/api/scenarios/A/replay", json={}, headers=sre).json()["id"]
    drain("worker-1")
    (inc,) = [i for i in client.get("/api/incidents").json() if i["run_id"] == run_id]
    assert inc["status"] == "AWAITING_APPROVAL", "the chain ran to a plan with the model and Collector down"
    assert client.get(f"/api/incidents/{inc['id']}/attribution").json()["verdict"] == "attributed"

    # both outages are labelled, not hidden
    ready = client.get("/api/ready").json()
    assert {"llm", "metrics_collector"} <= set(ready["degraded"]), ready
    report = client.get("/api/slo/payments-api/report", params={"run_id": run_id}).json()
    assert report["metrics_served_by"].startswith("fixture (failover: degraded: collector unavailable")

    plan = client.get(f"/api/incidents/{inc['id']}/plans").json()[-1]
    action_id = plan["primary_action_id"]
    r = client.post(f"/api/incidents/{inc['id']}/approvals", headers=sre,
                    json={"action_id": action_id, "decision": "approve", "rationale": "chaos drill"})
    assert r.status_code == 200, r.text

    # The worker takes the execute job, applies the action, and dies before acknowledging it.
    job_id = svc.enqueue("execute_action", {"incident_id": inc["id"], "plan_id": plan["id"],
                                            "action_id": action_id, "actor": "sre-chaos", "role": "sre",
                                            "idempotency_key": "chaos-a-revert"})
    job = svc.store.claim_next(["execute_action"], "worker-dies", 0.5)
    assert job["id"] == job_id
    handlers["execute_action"](job["payload"], svc)
    executed = [e for e in svc.store.load(inc["id"]) if e.type == "action_executed"]
    assert len(executed) == 1

    # After the lease a new worker takes the job over; the action is replayed, not applied again.
    time.sleep(0.6)  # the dead worker's lease runs out
    drain("worker-2")
    events = svc.store.load(inc["id"])
    assert len([e for e in events if e.type == "action_executed"]) == 1, "applied once"
    assert len([e for e in events if e.type == "action_replayed"]) == 1, "the rerun is recorded, not dropped"
    assert svc.store.job(job_id)["dispatched_at"] is not None, "not lost: the job completed"
    assert svc.store.queue_stats()["depth"] == 0
