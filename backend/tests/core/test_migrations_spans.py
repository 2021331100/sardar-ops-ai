"""`spans` (Omi, evidence) and `platform_spans` (Sagor, own telemetry) must not collide.

Regression: the platform migration once created `spans` first, so the evidence table was never made and the
Correlate stage failed with "no such column: id" on every fresh database.
"""
from __future__ import annotations

import sqlite3

from sardar.adapters.store.migrate import migrate

EVIDENCE = ["run_id", "id", "trace_id", "span_id", "parent_span_id", "service", "kind", "status_code",
            "attributes_json"]
PLATFORM = ["ts", "trace_id", "span_id", "parent_id", "name", "ms", "status", "process", "attrs_json"]


def columns(db, table):
    with sqlite3.connect(db) as conn:
        return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


def test_fresh_database_has_both_tables(tmp_path):
    db = tmp_path / "fresh.db"
    migrate(db)
    assert columns(db, "spans") == EVIDENCE
    assert columns(db, "platform_spans") == PLATFORM


def test_database_migrated_before_the_fix_is_repaired(tmp_path):
    db = tmp_path / "old.db"
    migrate(db)
    with sqlite3.connect(db) as conn:  # recreate the broken state: platform columns under `spans`, no platform_spans
        conn.execute("DROP TABLE spans")
        conn.execute("DROP TABLE platform_spans")
        conn.execute("CREATE TABLE spans (ts TEXT NOT NULL, trace_id TEXT NOT NULL, span_id TEXT NOT NULL, "
                     "parent_id TEXT, name TEXT NOT NULL, ms REAL NOT NULL, status TEXT NOT NULL, "
                     "process TEXT NOT NULL, attrs_json TEXT NOT NULL DEFAULT '{}')")
        conn.execute("DELETE FROM schema_migrations WHERE name IN "
                     "('00_sagor_core_04_platform_spans.sql', '20_omi_02_spans_repair.sql')")
    applied = migrate(db)
    assert applied == ["00_sagor_core_04_platform_spans.sql", "20_omi_02_spans_repair.sql"]
    assert columns(db, "spans") == EVIDENCE
    assert columns(db, "platform_spans") == PLATFORM
