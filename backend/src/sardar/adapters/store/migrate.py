"""Apply backend/migrations/*.sql in filename order, once each. Owner: Sagor.

Usage: python -m sardar.adapters.store.migrate [--db data/sardar.db]
Prefixes keep owners apart: 00_sagor_*, 10_milon_*, 20_omi_*, 30_ebratul_*.
"""

from __future__ import annotations

import argparse
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

T = TypeVar("T")

MIGRATIONS_DIR = Path(__file__).resolve().parents[4] / "migrations"


def _while_locked(fn: Callable[[], T], seconds: float = 10.0) -> T:
    """Run `fn`, retrying while SQLite says the database is locked or busy.

    Switching a new file to WAL needs an exclusive lock, and SQLite answers SQLITE_BUSY at once instead of
    calling the busy handler. Two API instances and the worker start together (make up), so the processes
    that lose that race wait a little and try again.
    """
    end = time.monotonic() + seconds
    while True:
        try:
            return fn()
        except sqlite3.OperationalError as exc:
            text = str(exc)
            if ("locked" not in text and "busy" not in text) or time.monotonic() > end:
                raise
            time.sleep(0.05)


def connect(db_path: str | Path) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=5.0, isolation_level=None)
    conn.execute("PRAGMA busy_timeout=5000")
    _while_locked(lambda: conn.execute("PRAGMA journal_mode=WAL"))
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def migrate(db_path: str | Path, migrations_dir: Path = MIGRATIONS_DIR) -> list[str]:
    conn = connect(db_path)
    try:
        _while_locked(lambda: conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"
        ))
        done = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
        applied: list[str] = []
        for path in sorted(migrations_dir.glob("*.sql")):
            if path.name in done:
                continue
            # IMMEDIATE takes the write lock up front and waits busy_timeout for it. A deferred BEGIN that
            # upgrades to a write in WAL mode can fail at once with "database is locked". Two API instances
            # and the worker start together (make up), so re-check under the lock: another process may have
            # applied this file since the read above.
            _while_locked(lambda: conn.execute("BEGIN IMMEDIATE"))
            if conn.execute("SELECT 1 FROM schema_migrations WHERE name = ?", (path.name,)).fetchone():
                conn.execute("ROLLBACK")
                continue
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
        return applied
    finally:
        conn.close()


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
