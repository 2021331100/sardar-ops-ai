"""Migrations from different owners never collide, and the spans collision repair works. Owner: Sagor."""

from __future__ import annotations

import re
import sqlite3
from collections import defaultdict

from sardar.adapters.store.migrate import MIGRATIONS_DIR, migrate

NAME = re.compile(r"CREATE\s+(?:UNIQUE\s+)?(TABLE|INDEX)\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)", re.IGNORECASE)


def test_no_two_migration_files_create_the_same_table_or_index():
    """`IF NOT EXISTS` hides a collision: the second owner's table is silently never created."""
    owners: dict[tuple[str, str], set[str]] = defaultdict(set)
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        for kind, name in NAME.findall(path.read_text(encoding="utf-8")):
            owners[(kind.upper(), name.lower())].add(path.name)
    clashes = {f"{k} {n}": sorted(files) for (k, n), files in owners.items() if len(files) > 1}
    assert clashes == {}, f"rename one of them (prefix with the owner's area): {clashes}"


def _cols(db, table):
    return {r[1] for r in sqlite3.connect(db).execute(f"PRAGMA table_info({table})")}


def test_fresh_database_has_both_span_tables(tmp_path):
    db = tmp_path / "fresh.db"
    migrate(db)
    assert {"run_id", "attributes_json"} <= _cols(db, "spans")
    assert {"name", "ms", "process"} <= _cols(db, "platform_spans")


def test_repair_moves_the_platform_table_out_of_spans(tmp_path):
    db = tmp_path / "old.db"
    migrate(db)
    conn = sqlite3.connect(db)  # rebuild the broken state an earlier version left behind
    conn.executescript("""
        DROP TABLE spans; DROP TABLE platform_spans;
        CREATE TABLE spans (ts TEXT NOT NULL, trace_id TEXT NOT NULL, span_id TEXT NOT NULL, parent_id TEXT,
            name TEXT NOT NULL, ms REAL NOT NULL, status TEXT NOT NULL, process TEXT NOT NULL,
            attrs_json TEXT NOT NULL DEFAULT '{}');
        CREATE INDEX idx_spans_trace ON spans(trace_id);
        INSERT INTO spans VALUES ('2026-12-04T00:00:00+00:00', 't', 's', NULL, 'stage.observe', 1.0, 'ok', 'w', '{}');
    """)
    conn.close()

    assert "repair: platform_spans" in migrate(db)
    assert {"run_id", "attributes_json"} <= _cols(db, "spans")
    rows = sqlite3.connect(db).execute("SELECT name FROM platform_spans").fetchall()
    assert rows == [("stage.observe",)]
    assert migrate(db) == []  # second run: nothing to do
