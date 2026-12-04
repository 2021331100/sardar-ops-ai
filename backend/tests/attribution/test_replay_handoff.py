"""Replay hand-off into the evidence store (owner: Omi).

Milon's replay imports ``store_logs``, ``store_spans`` and ``store_changes`` by module path.
Without them the replay records "pending" and no attribution can cite a log, span or
change. These tests pin the names, both record shapes (part 1 fixture rows and OTLP), and
the whole path through ``POST /api/scenarios/{id}/replay``.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sardar.adapters.changes.ingest import store_changes
from sardar.adapters.ingest.replay import HANDOFFS
from sardar.adapters.logs.evidence import EvidenceRepo
from sardar.adapters.logs.ingest import store_logs
from sardar.adapters.store.migrate import migrate
from sardar.adapters.traces.ingest import store_spans
from sardar.app import config
from sardar.domain.types import ScenarioRun

FIXTURES = Path(__file__).resolve().parents[3] / "pset_final" / "fixtures"
T = datetime(2026, 12, 2, tzinfo=UTC)


def _fixture(rel: str) -> dict:
    path = FIXTURES / rel
    if not path.exists():
        pytest.skip("organizer fixtures not present")
    return json.loads(path.read_text(encoding="utf-8"))


def _run(run_id: str) -> ScenarioRun:
    return ScenarioRun(run_id, "T", None, "corrected", T, T, T)


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = tmp_path / "handoff.db"
    monkeypatch.setenv("SARDAR_DB", str(path))
    config.settings.cache_clear()
    migrate(path)
    yield path
    config.settings.cache_clear()


def test_replay_finds_every_handoff_by_name():
    import importlib

    for module, func in HANDOFFS.values():
        assert callable(getattr(importlib.import_module(module), func))


def test_part1_rows_are_stored_like_a_direct_ingest(db):
    data = _fixture("scenario-A.compact.json")
    run = _run("RUN-H1")
    assert store_logs(run, data["log_lines"]) == len(data["log_lines"])
    assert store_spans(run, data["trace_spans"]) == len(data["trace_spans"])
    assert store_changes(run, data["config_revisions"], context=data.get("context")) == len(
        data["config_revisions"]
    )

    repo = EvidenceRepo(db)
    first = data["log_lines"][0]["id"]
    assert repo.logs.get("RUN-H1", first) is not None
    assert repo.changes("RUN-H1").searched_sources() == ["git"]


@pytest.mark.parametrize("as_list", [False, True])
def test_otlp_payload_or_its_resource_list_is_stored(db, as_list):
    data = _fixture("advanced/scenario-I.json")
    logs, traces = data["otlp"]["logs"], data["otlp"]["traces"]
    run = _run("RUN-H2")
    n_logs = store_logs(run, logs["resourceLogs"] if as_list else logs)
    n_spans = store_spans(run, traces["resourceSpans"] if as_list else traces)
    n_changes = store_changes(run, data["change_events"])
    assert n_logs > 0 and n_spans > 0 and n_changes == len(data["change_events"])
    assert set(EvidenceRepo(db).changes("RUN-H2").searched_sources()) >= {"git", "gitops"}


def test_bad_or_empty_records_store_nothing(db):
    run = _run("RUN-H3")
    assert store_logs(run, []) == 0
    assert store_spans(run, ["resourceSpans"]) == 0  # a dict turned into its key names stores nothing
    assert store_changes(run, None) == 0


def test_replay_route_stores_evidence_a_cause_can_cite(db):
    if not (FIXTURES / "index.json").exists():
        pytest.skip("organizer fixtures not present")
    from sardar.app.main import create_app

    client = TestClient(create_app())
    r = client.post("/api/scenarios/A/replay", headers={"X-Role": "sre", "X-Actor": "sre-demo"}, json={})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["counts"]["handoff"] == {"logs": "stored", "spans": "stored", "changes": "stored"}
    data = _fixture("scenario-A.compact.json")
    change = data["config_revisions"][0]["id"]
    opened = client.get(f"/api/evidence/change/{change}", params={"run_id": body["id"]})
    assert opened.status_code == 200, opened.text
