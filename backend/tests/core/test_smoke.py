"""Skeleton smoke test: app starts, every router is mounted, health/ready respond. Owner: Sagor."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sardar.adapters.store.migrate import migrate
from sardar.app import config


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SARDAR_DB", str(tmp_path / "test.db"))
    config.settings.cache_clear()
    from sardar.app.main import create_app

    yield TestClient(create_app())
    config.settings.cache_clear()


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "alive"


def test_ready_is_503_until_migrated(client):
    assert client.get("/api/ready").status_code == 503
    migrate(config.settings().db_path)
    r = client.get("/api/ready")
    assert r.status_code == 200 and r.json()["ready"] is True


def test_openapi_lists_api_prefix(client):
    spec = client.get("/api/openapi.json").json()
    assert "/api/health" in spec["paths"]


def test_events_table_is_append_only(tmp_path):
    import sqlite3

    db = tmp_path / "e.db"
    migrate(db)
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO events(id, entity_id, entity_type, type, actor, role, ts, payload_json) "
        "VALUES ('EVT-000001','INC-0001','incident','incident_detected','auto-agent','agent','t','{}')"
    )
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE events SET type='x'")
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM events")


def test_platform_status_reports_worker_and_queue(client):
    migrate(config.settings().db_path)
    from sardar.app import deps

    body = client.get("/api/platform/status").json()
    assert body["worker"]["alive"] is False and "no heartbeat" in body["worker"]["reason"]
    s = deps.store()
    s.enqueue("run_pipeline", {"run_id": "RUN-0001"})
    s.beat("worker", "w-1", {"topics": ["run_pipeline"]})
    body = client.get("/api/platform/status").json()
    assert body["worker"]["alive"] is True and body["queue"]["depth"] == 1
