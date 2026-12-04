"""Replay hands the fixture context to store_changes (owner: Milon).

The context holds the remediation attempt that attribution needs for H. Without it the
replay stored only the change rows, and H stayed declined.
"""

from __future__ import annotations

from datetime import UTC, datetime

import sardar.adapters.changes.ingest as changes_ingest
import sardar.adapters.logs.ingest as logs_ingest
from sardar.adapters.ingest.replay import _handoff
from sardar.domain.types import ScenarioRun

T = datetime(2026, 12, 2, tzinfo=UTC)


def _run() -> ScenarioRun:
    return ScenarioRun("run-ctx", "H", None, "corrected", T, T, T)


def test_changes_handoff_passes_fixture_context(monkeypatch):
    seen = {}

    def fake(run, records, db_path=None, context=None):
        seen["records"], seen["context"] = records, context
        return len(records)

    monkeypatch.setattr(changes_ingest, "store_changes", fake)
    ctx = {"remediation_attempt": {"applied_value": "x"}}
    assert _handoff(_run(), "changes", [{"id": "c1"}], ctx) == "stored"
    assert seen["records"] == [{"id": "c1"}]
    assert seen["context"] == ctx


def test_changes_handoff_without_context_sends_empty_dict(monkeypatch):
    seen = {}
    monkeypatch.setattr(changes_ingest, "store_changes",
                        lambda run, records, db_path=None, context=None: seen.setdefault("c", context))
    _handoff(_run(), "changes", [{"id": "c1"}])
    assert seen["c"] == {}


def test_logs_handoff_is_called_without_context(monkeypatch):
    calls = []
    monkeypatch.setattr(logs_ingest, "store_logs", lambda run, records, db_path=None: calls.append(records))
    assert _handoff(_run(), "logs", [{"line": "x"}], {"ignored": True}) == "stored"
    assert calls == [[{"line": "x"}]]
