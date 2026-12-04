"""Apply backend/migrations/*.sql in filename order, once each. Owner: Sagor.

Usage: python -m sardar.adapters.store.migrate [--db data/sardar.db]
Prefixes keep owners apart: 00_sagor_*, 10_milon_*, 20_omi_*, 30_ebratul_*.
"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).resolve().parents[4] / "migrations"


def connect(db_path: str | Path) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=5.0, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def migrate(db_path: str | Path, migrations_dir: Path = MIGRATIONS_DIR) -> list[str]:
    conn = connect(db_path)
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        done = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
        applied: list[str] = []
        for path in sorted(migrations_dir.glob("*.sql")):
            if path.name in done:
                continue
            conn.execute("BEGIN")
            try:
                for statement in path.read_text(encoding="utf-8").split(";\n"):
                    if statement.strip():
                        conn.execute(statement)
                conn.execute(
                    "INSERT INTO schema_migrations(name, applied_at) VALUES (?, strftime('%Y-%m-%dT%H:%M:%fZ','now'))",
                    (path.name,),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            applied.append(path.name)
        if _repair_platform_spans(conn, migrations_dir):
            applied.append("repair: platform_spans")
        return applied
    finally:
        conn.close()


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _repair_platform_spans(conn: sqlite3.Connection, migrations_dir: Path) -> bool:
    """One-off repair for a name collision (fixed 2026-12-04).

    An earlier 00_sagor_core_03_platform.sql created the platform's own span table as `spans`, the name Omi's
    20_omi_01_evidence.sql uses for fixture traces. On a database migrated with that version, `spans` has the
    platform schema and Omi's CREATE ... IF NOT EXISTS was skipped. Move the platform table to
    `platform_spans` (its rows are disposable telemetry) and re-run Omi's idempotent statements so his table
    and index exist. Returns True when it repaired something.
    """
    cols = _columns(conn, "spans")
    if not cols or "run_id" in cols or "ms" not in cols:
        return False  # no table, or already Omi's schema
    conn.execute("BEGIN")
    try:
        conn.execute("DROP INDEX IF EXISTS idx_spans_ts")
        conn.execute("DROP INDEX IF EXISTS idx_spans_trace")
        if _columns(conn, "platform_spans"):
            conn.execute("DROP TABLE spans")
        else:
            conn.execute("ALTER TABLE spans RENAME TO platform_spans")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_platform_spans_ts ON platform_spans(ts)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_platform_spans_trace ON platform_spans(trace_id)")
        for path in sorted(migrations_dir.glob("*.sql")):
            text = path.read_text(encoding="utf-8")
            if "CREATE TABLE IF NOT EXISTS spans" in text:  # the owner's own idempotent migration
                for statement in text.split(";\n"):
                    if statement.strip():
                        conn.execute(statement)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    return True


def pending(db_path: str | Path, migrations_dir: Path = MIGRATIONS_DIR) -> list[str]:
    if not Path(db_path).exists():
        return [p.name for p in sorted(migrations_dir.glob("*.sql"))]
    conn = sqlite3.connect(str(db_path))
    try:
        try:
            done = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
        except sqlite3.OperationalError:
            done = set()
        return [p.name for p in sorted(migrations_dir.glob("*.sql")) if p.name not in done]
    finally:
        conn.close()


def main() -> None:
    from sardar.app.config import settings

    parser = argparse.ArgumentParser(description="Apply SQL migrations")
    parser.add_argument("--db", default=str(settings().db_path))
    args = parser.parse_args()
    applied = migrate(args.db)
    print(f"migrations applied: {applied or 'none (up to date)'} -> {args.db}")


if __name__ == "__main__":
    main()
