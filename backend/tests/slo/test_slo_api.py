"""Milon's API: scenarios, replay, runs, observations, SLO report, config change with
recompute, export, impact and budgets. Observe is run directly (the worker job does the
same once Sagor wires run_pipeline)."""
from __future__ import annotations

import pytest
import yaml
from fastapi.testclient import TestClient

from sardar.adapters.ingest.replay import build_observe_stages
from sardar.adapters.store.migrate import migrate
from sardar.app import config, deps
from sardar.app.routers.slo import observe_store
from sardar.domain.pipeline import Pipeline
from sardar.domain.types import PipelineContext

SRE = {"X-Role": "sre", "X-Actor": "sre-demo"}
MANAGER = {"X-Role": "manager", "X-Actor": "manager-demo"}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SARDAR_DB", str(tmp_path / "api.db"))
    config.settings.cache_clear()
    migrate(config.settings().db_path)
    from sardar.app.main import create_app
    yield TestClient(create_app())
    config.settings.cache_clear()


def replay(client, scenario, **body):
    r = client.post(f"/api/scenarios/{scenario}/replay", json=body or None, headers=SRE)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def observe(run_id):
    obs = observe_store()
    ctx = PipelineContext(run=obs.scenario_run(obs.get_run(run_id)), incident=None, anomaly=None)
    cmd = deps.incident_command()
    Pipeline(build_observe_stages(obs), cmd).run(ctx)
    return ctx


def test_scenarios_come_from_the_fixture_index(client):
    rows = client.get("/api/scenarios").json()
    ids = {r["id"] for r in rows}
    assert {"A", "H"} <= ids and any(r["part"] == "II" for r in rows) and any(r["part"] == "variant" for r in rows)


def test_replay_needs_role_headers_and_known_scenario(client):
    assert client.post("/api/scenarios/A/replay").status_code == 422
    r = client.post("/api/scenarios/ZZ/replay", headers=SRE)
    assert r.status_code == 404 and r.json()["error"] == "NOT_FOUND"
    bad = client.post("/api/scenarios/A/replay", json={"reading": "nope"}, headers=SRE)
    assert bad.status_code == 422 and bad.json()["error"] == "VALIDATION_FAILED"


def test_run_detail_and_observations(client):
    run_id = replay(client, "C")
    run = client.get(f"/api/runs/{run_id}").json()
    assert run["stored"]["request_observations"] == run["counts"]["requests"] and run["incidents"] == []
    page = client.get("/api/observations", params={"run_id": run_id, "limit": 5}).json()
    assert page["total"] == run["counts"]["requests"] and len(page["items"]) == 5
    metrics = client.get("/api/observations", params={"run_id": run_id, "kind": "metrics"}).json()
    assert metrics["total"] == run["counts"]["metrics"]
    assert client.get("/api/runs/RUN-9999").status_code == 404
    assert [r["id"] for r in client.get("/api/runs", params={"scenario": "C"}).json()] == [run_id]


def test_report_shows_both_paths_exclusions_and_tiers(client):
    run_id = replay(client, "C")
    rep = client.get("/api/slo/payments-api/report", params={"run_id": run_id}).json()
    w = rep["window"]
    assert (w["sli"]["bad"], w["sli"]["total"]) == (105, 21000)
    assert w["paths_agree"] is True and w["metric_sli"]["path"] == "metric"
    shed = next(e for e in w["exclusions"] if e["removed"] == 9000)
    assert shed["sli_without_rule"] < w["sli"]["sli"]
    assert len(w["tiers"]) == 4 and any(t["firing"] for t in w["tiers"])
    assert rep["long_window"] is None
    assert client.get("/api/slo/nope/report").status_code == 404


def test_long_window_report_has_chart_gaps_and_resets(client):
    run_id = replay(client, "N")
    lw = client.get("/api/slo/payments-api/report", params={"run_id": run_id}).json()["long_window"]
    assert lw["gaps"] and lw["resets"]
    lat = next(i for i in lw["indicators"] if i["kind"] == "latency")
    assert lat["results"][0]["page"] and lat["chart"] and lat["first_page"] is not None
    merchant = next(i for i in lw["indicators"] if i["group_by"] == "merchant")
    assert any(r["page"] for r in merchant["results"])


def test_config_change_recomputes_open_incidents_without_reingest(client):
    run_id = replay(client, "A")
    inc = observe(run_id).incident
    stored_before = client.get(f"/api/runs/{run_id}").json()["stored"]
    r = client.put("/api/slo/config", headers=SRE,
                   json={"reason": "demo: loosen to 99%", "services": {"payments-api": {"objective": 0.99}}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["version"] == "v1" and body["previous_version"] == "file"
    row = next(x for x in body["recomputed"] if x["incident_id"] == inc.id)
    assert row["after"]["single_window_burn"] == pytest.approx(row["before"]["single_window_burn"] / 10)
    detail = client.get(f"/api/incidents/{inc.id}").json()
    assert detail["sli"]["config_version"] == "v1" and detail["sli"]["objective"] == 0.99
    assert client.get(f"/api/runs/{run_id}").json()["stored"] == stored_before
    assert client.get("/api/slo/config").json()["history"][0]["reason"] == "demo: loosen to 99%"
    assert client.get("/api/slo").json()["config_version"] == "v1"


def test_config_change_is_validated_and_role_checked(client):
    assert client.put("/api/slo/config", json={"reason": "x"}, headers=MANAGER).status_code == 403
    r = client.put("/api/slo/config", headers=SRE, json={"reason": "x", "services": {"payments-api": {"objective": 2}}})
    assert r.status_code == 422
    r = client.put("/api/slo/config", headers=SRE, json={"reason": "x", "exclusions": {"no-such-rule": False}})
    assert r.status_code == 404


def test_exclusion_toggle_changes_the_indicator(client):
    run_id = replay(client, "B")
    client.put("/api/slo/config", headers=SRE, json={"reason": "count canary", "exclusions": {"canary-route": False}})
    w = client.get("/api/slo/payments-api/report", params={"run_id": run_id}).json()["window"]
    canary = next(e for e in w["exclusions"] if e["rule_id"] == "canary-route")
    assert not canary["enabled"] and canary["removed"] == 0 and w["sli"]["bad"] > 4000


def test_export_formats(client):
    prom = client.get("/api/slo/export", params={"format": "prometheus"})
    assert prom.status_code == 200 and yaml.safe_load(prom.text)["groups"]
    docs = [d for d in yaml.safe_load_all(client.get("/api/slo/export").text) if d]
    assert all(d["apiVersion"] == "openslo/v1" for d in docs)


def test_impact_and_budgets(client):
    run_id = replay(client, "D")
    inc = observe(run_id).incident
    imp = client.get(f"/api/incidents/{inc.id}/impact").json()
    assert imp["severity"] == "SEV-1" and imp["impact"]["amplification"] == pytest.approx(3)
    assert client.get("/api/incidents/INC-9999/impact").status_code == 404
    b = client.get("/api/budgets").json()
    row = next(r for r in b["incidents"] if r["incident_id"] == inc.id)
    assert row["budget_consumed"] == 1200 and 0 < row["share_of_budget"] < 1
    assert "by_service" not in b
    grp = next(g for g in b["by_run"] if g["service"] == "payments-api" and g["run_id"] == run_id)
    assert grp["budget_consumed"] >= 1200 and 0 < grp["share_of_budget"] < 1
    run_b = replay(client, "D")                                      # second run: own budget, not summed
    observe(run_b)
    groups = [g for g in client.get("/api/budgets").json()["by_run"] if g["service"] == "payments-api"]
    assert {g["run_id"] for g in groups} >= {run_id, run_b} and all(g["share_of_budget"] < 1 for g in groups)


def test_services_and_overview(client):
    assert client.get("/api/services").json()[0]["service"] == "payments-api"
    assert client.get("/api/slo").json()["services"] == []           # no run yet
    replay(client, "A")
    row = client.get("/api/slo").json()["services"][0]
    assert row["page"] and row["single_window_burn"] == pytest.approx(142, rel=0.01)
