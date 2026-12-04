"""Shared helpers for Milon's acceptance tests (B, C, D, E, N). Owner: Milon.

Expected numbers are read from the organizer's acceptance files, never typed in here, and
every case goes the whole way: HTTP replay -> store -> Collect + Observe -> HTTP reads.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sardar.adapters.ingest.replay import build_observe_stages
from sardar.adapters.store.migrate import migrate
from sardar.app import config, deps
from sardar.app.routers.slo import observe_store
from sardar.domain.pipeline import Pipeline
from sardar.domain.types import PipelineContext

REPO = Path(__file__).resolve().parents[3]
CASES = REPO / "pset_final" / "tests" / "acceptance"
SRE = {"X-Role": "sre", "X-Actor": "sre-demo"}
SERVICE = "payments-api"


def case(file: str, case_id: str) -> dict:
    path = CASES / file
    if not path.exists():
        # case() runs at import time (CASE = case(...)), so skip the whole module when the organizer pack is absent (CI).
        pytest.skip("organizer acceptance cases not present (pset_final/ is not cloned)", allow_module_level=True)
    data = json.loads(path.read_text(encoding="utf-8"))
    return next(c for c in data["cases"] if c["id"] == case_id)


def expected(c: dict, reading: str) -> dict:
    """Part I numbers are the case's top level; the corrected reading overrides what it lists."""
    out = {k: v for k, v in c.items() if k not in ("corrected", "part1")}
    out["excluded"] = dict(c.get("excluded") or {})
    out["user_visible"] = dict(c.get("user_visible") or {})
    patch = c.get(reading) or {}
    for key in ("excluded", "user_visible"):
        out[key].update(patch.get(key) or {})
    for key, value in patch.items():
        if key not in ("excluded", "user_visible"):
            out[key] = value
    if reading == "corrected" and "user_visible" in patch and "error_rate" not in patch["user_visible"]:
        out["user_visible"].pop("error_rate", None)
    return out


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SARDAR_DB", str(tmp_path / "acceptance.db"))
    config.settings.cache_clear()
    migrate(config.settings().db_path)
    from sardar.app.main import create_app
    yield TestClient(create_app())
    config.settings.cache_clear()


def replay_and_observe(client: TestClient, scenario: str, reading: str = "corrected"):
    r = client.post(f"/api/scenarios/{scenario}/replay", json={"reading": reading}, headers=SRE)
    assert r.status_code == 201, r.text
    run_id = r.json()["id"]
    assert client.get("/api/incidents").json() == [], "loading a fixture must not open an incident"
    obs = observe_store()
    ctx = PipelineContext(run=obs.scenario_run(obs.get_run(run_id)), incident=None, anomaly=None)
    cmd = deps.incident_command()
    outcome = Pipeline(build_observe_stages(obs), cmd).run(ctx)
    return run_id, ctx, outcome


def window(client: TestClient, run_id: str) -> dict:
    return client.get(f"/api/slo/{SERVICE}/report", params={"run_id": run_id}).json()["window"]


def check_counts(w: dict, exp: dict, reading: str) -> None:
    removed = {e["rule_id"]: e["removed"] for e in w["exclusions"]}
    for rule, count in exp["excluded"].items():
        assert removed[rule] == count, f"{rule}: removed {removed[rule]}, expected {count}"
    uv = exp["user_visible"]
    assert (w["sli"]["bad"], w["sli"]["total"]) == (uv["errors"], uv["total"])
    if "error_rate" in uv:
        assert w["sli"]["error_rate"] == pytest.approx(uv["error_rate"], abs=5e-4)
    assert w["sli"]["single_window_burn"] == pytest.approx(uv["burn_rate"], rel=0.05)
    if reading == "part1":                                   # raw totals are stated for the Part I files
        assert (w["sli"]["raw_bad"], w["sli"]["raw_total"]) == (exp["raw_errors"], exp["requests"])
