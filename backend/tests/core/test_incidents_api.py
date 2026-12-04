"""Incidents router: list/filter, detail, PATCH, reopen, history, error bodies (statement §12). Owner: Sagor."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from sardar.adapters.store.migrate import migrate
from sardar.app import config, deps
from sardar.domain.events import EventType as E
from sardar.domain.types import Anomaly, Status

SRE = {"X-Role": "sre", "X-Actor": "sre-demo"}
AGENT = {"X-Role": "agent", "X-Actor": "auto-agent"}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("SARDAR_DB", str(tmp_path / "api.db"))
    config.settings.cache_clear()
    migrate(config.settings().db_path)
    from sardar.app.main import create_app

    svc = deps.incident_command()
    yield TestClient(create_app()), svc
    config.settings.cache_clear()


def open_incident(svc, signature="availability:ledger-service", service="ledger-service"):
    a = Anomaly("RUN-0001", service, "availability", signature, datetime(2026, 12, 4, tzinfo=UTC), None, {})
    return svc.open(a, "auto-agent")


def test_list_detail_and_filters(env):
    client, svc = env
    a = open_incident(svc)
    open_incident(svc, "availability:fx-rates-service", "fx-rates-service")
    assert len(client.get("/api/incidents").json()) == 2
    rows = client.get("/api/incidents", params={"service": "ledger-service"}).json()
    assert [r["id"] for r in rows] == [a.id]
    assert client.get("/api/incidents", params={"status": "RESOLVED"}).json() == []
    detail = client.get(f"/api/incidents/{a.id}").json()
    assert detail["status"] == "DETECTED" and detail["service"] == "ledger-service"


def test_list_rows_equal_the_detail_docs(env):
    # the list sends the stored projection docs as they are; they must stay identical to the detail route
    client, svc = env
    a = open_incident(svc)
    svc.transition(a.id, Status.ATTRIBUTING, "correlate", "auto-agent", "agent")
    open_incident(svc, "availability:fx-rates-service", "fx-rates-service")
    r = client.get("/api/incidents")
    assert r.headers["content-type"].startswith("application/json")
    rows = r.json()
    assert len(rows) == 2
    for row in rows:
        assert row == client.get(f"/api/incidents/{row['id']}").json()


def test_unknown_filter_value_is_422(env):
    client, _ = env
    r = client.get("/api/incidents", params={"status": "DONE"})
    assert r.status_code == 422 and r.json()["error"] == "VALIDATION_FAILED"


def test_unknown_incident_is_404_with_same_id(env):
    client, svc = env
    open_incident(svc)
    r = client.get("/api/incidents/INC-9999")
    assert r.status_code == 404
    assert r.json()["error"] == "NOT_FOUND" and "INC-9999" in r.json()["message"]


def test_patch_severity_records_reason(env):
    client, svc = env
    inc = open_incident(svc)
    r = client.patch(f"/api/incidents/{inc.id}", json={"severity": "SEV-2", "reason": "canary only"}, headers=SRE)
    assert r.status_code == 200 and r.json()["severity"] == "SEV-2"
    hist = client.get(f"/api/history/{inc.id}").json()
    sev = [h for h in hist if h["type"] == E.SEVERITY_CHANGED][0]
    assert sev["payload"] == {"from": "UNATTRIBUTED", "to": "SEV-2", "reason": "canary only"}
    assert sev["actor"] == "sre-demo" and sev["category"] == "decision"


def test_patch_needs_reason_headers_and_human_role(env):
    client, svc = env
    inc = open_incident(svc)
    assert client.patch(f"/api/incidents/{inc.id}", json={"severity": "SEV-2"}, headers=SRE).status_code == 422
    assert client.patch(f"/api/incidents/{inc.id}", json={"severity": "SEV-2", "reason": "x"}).status_code == 422
    r = client.patch(f"/api/incidents/{inc.id}", json={"severity": "SEV-2", "reason": "x"}, headers=AGENT)
    assert r.status_code == 403 and r.json()["error"] == "FORBIDDEN_ROLE" and "sre" in r.json()["detail"]


def test_patch_to_needs_review_from_wrong_status_is_409_and_keeps_state(env):
    client, svc = env
    inc = open_incident(svc)
    r = client.patch(f"/api/incidents/{inc.id}", json={"status": "NEEDS_REVIEW", "reason": "ambiguous"}, headers=SRE)
    assert r.status_code == 409 and r.json()["error"] == "INVALID_TRANSITION"
    assert "DETECTED" in r.json()["detail"]
    assert client.get(f"/api/incidents/{inc.id}").json()["status"] == "DETECTED"
    svc.transition(inc.id, Status.ATTRIBUTING, "go", "auto-agent", "agent")
    r = client.patch(f"/api/incidents/{inc.id}", json={"status": "NEEDS_REVIEW", "reason": "ambiguous"}, headers=SRE)
    assert r.status_code == 200 and r.json()["status"] == "NEEDS_REVIEW"


def test_reopen_open_incident_is_409(env):
    client, svc = env
    inc = open_incident(svc)
    r = client.post(f"/api/incidents/{inc.id}/reopen", json={"reason": "came back"}, headers=SRE)
    assert r.status_code == 409 and r.json()["error"] == "INVALID_TRANSITION"


def test_history_filters_and_unknown_entity(env):
    client, svc = env
    inc = open_incident(svc)
    svc.record(inc.id, E.AGENT_STEP, "auto-agent", "agent", {"step": 1})
    hist = client.get(f"/api/history/{inc.id}").json()
    assert [h["type"] for h in hist] == [E.INCIDENT_DETECTED, E.AGENT_STEP]
    assert all({"id", "ts", "actor", "role", "payload"} <= h.keys() for h in hist)
    agent_only = client.get(f"/api/history/{inc.id}", params={"category": "agent"}).json()
    assert [h["type"] for h in agent_only] == [E.AGENT_STEP]
    r = client.get("/api/history/INC-4242")
    assert r.status_code == 404 and r.json()["error"] == "NOT_FOUND"
