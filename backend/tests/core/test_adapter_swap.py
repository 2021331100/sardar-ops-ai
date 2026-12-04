"""Swap live (statement §19): change one port's adapter in config/adapters.yaml and run the SAME incident
again, with no restart and no code change. Owner: Sagor."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from sardar.adapters.store.migrate import migrate
from sardar.app import config, deps
from sardar.app.worker import BUILTIN_HANDLERS, Worker

REPO = Path(__file__).resolve().parents[3]
pytestmark = pytest.mark.skipif(not (REPO / "pset_final" / "fixtures").exists(), reason="organizer pack not cloned")


def set_port(cfg_dir: Path, port: str, value: str) -> None:
    path = cfg_dir / "adapters.yaml"
    doc = yaml.safe_load(path.read_text())
    doc["ports"][port] = value
    path.write_text(yaml.safe_dump(doc, sort_keys=False))


def drain() -> None:
    extra, _ = deps.extra_job_handlers()
    worker = Worker(deps.services(), {**BUILTIN_HANDLERS, **extra}, [], owner="swap-test")
    for _ in range(20):
        if worker.process_once() is None:
            return
    raise AssertionError("queue did not drain")


@pytest.fixture()
def env(tmp_path, monkeypatch):
    cfg = tmp_path / "config"
    shutil.copytree(REPO / "config", cfg)
    monkeypatch.setenv("SARDAR_CONFIG_DIR", str(cfg))
    monkeypatch.setenv("SARDAR_DB", str(tmp_path / "swap.db"))
    config.settings.cache_clear()
    deps._stores.clear()
    migrate(config.settings().db_path)
    yield cfg
    config.settings.cache_clear()
    deps._stores.clear()


def test_reasoning_port_swaps_on_the_same_incident_without_restart(env):
    from fastapi.testclient import TestClient

    from sardar.app.main import create_app

    set_port(env, "reasoning", "rules")
    client = TestClient(create_app(background=False))
    sre = {"X-Role": "sre", "X-Actor": "sre-demo"}
    run_id = client.post("/api/scenarios/A/replay", json={}, headers=sre).json()["id"]
    drain()
    (inc,) = [i for i in client.get("/api/incidents").json() if i["run_id"] == run_id]
    before = len(deps.store().load(inc["id"]))
    assert client.get("/api/platform/status").json()["adapters"]["reasoning"] == "rules"

    set_port(env, "reasoning", "fault")  # the only change: one line of config, same process
    assert client.get("/api/platform/status").json()["adapters"]["reasoning"] == "fault"
    deps.services().enqueue("resume_pipeline", {"incident_id": inc["id"], "from_stage": "correlate"})
    drain()

    events = deps.store().load(inc["id"])
    assert len(events) > before, "the same incident ran again"
    rerun = events[before:]
    assert any(e.type == "agent_step" for e in rerun)
    # The fault adapter replays bad model output; the guardrails (code, not the model) must reject it.
    assert any(e.type == "guardrail_triggered" for e in rerun) or any(
        g.get("verdict") == "reject" for e in rerun if e.type == "agent_step" for g in e.payload.get("guardrails", [])
    ), [e.type for e in rerun]
