"""Migrations from different owners never collide, and the spans collision repair works. Owner: Sagor."""

from __future__ import annotations

import re
import sqlite3
from collections import defaultdict

from sardar.adapters.store.migrate import MIGRATIONS_DIR, migrate

NAME = re.compile(r"CREATE\s+(?:UNIQUE\s+)?(TABLE|INDEX)\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)", re.IGNORECASE)


def owner(filename: str) -> str:
    """00_sagor_core_03_x.sql -> 00_sagor: the prefix CONTRACTS.md §2 gives each owner."""
    return "_".join(filename.split("_")[:2])


def test_no_two_owners_create_the_same_table_or_index():
    """`IF NOT EXISTS` hides a collision: the second owner's table is silently never created.
    One owner may create a name again in a later repair migration of their own."""
    owners: dict[tuple[str, str], set[str]] = defaultdict(set)
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        for kind, name in NAME.findall(path.read_text(encoding="utf-8")):
            owners[(kind.upper(), name.lower())].add(owner(path.name))
    clashes = {f"{k} {n}": sorted(o) for (k, n), o in owners.items() if len(o) > 1}
    assert clashes == {}, f"rename one of them (prefix with the owner's area): {clashes}"


def _cols(db, table):
    return {r[1] for r in sqlite3.connect(db).execute(f"PRAGMA table_info({table})")}


def test_fresh_database_has_both_span_tables(tmp_path):
    db = tmp_path / "fresh.db"
    migrate(db)
    assert {"run_id", "attributes_json"} <= _cols(db, "spans")
    assert {"name", "ms", "process"} <= _cols(db, "platform_spans")
