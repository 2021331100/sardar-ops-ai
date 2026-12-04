"""SQLite store for operator corrections and calibration runs (owner: Omi).

Tables ``corrections`` and ``calibration_runs`` (migrations/20_omi_*). Ids are
``COR-0001`` / ``CAL-0001``, assigned inside the write transaction.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from sardar.adapters.store.migrate import connect
from sardar.domain.codec import iso
from sardar.domain.learn.rules import LearnedRule


def _next_id(conn, table: str, prefix: str) -> str:
    (n,) = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
    return f"{prefix}-{n + 1:04d}"


class LearningStore:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = db_path

    # ------------------------------------------------------------ corrections
    def add_correction(
        self,
        *,
        incident_id: str,
        kind: str,
        actor: str,
        role: str,
        before: Any,
        after: Any,
        rationale: str,
        rule: dict | None,
        at: datetime,
    ) -> str:
        if rule is not None:
            LearnedRule.from_dict("COR-check", rationale, rule)  # reject a bad rule before writing anything
        conn = connect(self.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            cid = _next_id(conn, "corrections", "COR")
            conn.execute(
                "INSERT INTO corrections(id, incident_id, kind, actor, role, before_json, after_json, rationale,"
                " created_at, rule_json) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    cid,
                    incident_id,
                    kind,
                    actor,
                    role,
                    json.dumps(before, default=str),
                    json.dumps(after, default=str),
                    rationale,
                    iso(at),
                    json.dumps(rule) if rule else None,
                ),
            )
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()
        return cid

    def corrections(self) -> list[dict]:
        conn = connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT id, incident_id, kind, actor, role, rationale, created_at, rule_json FROM corrections"
                " ORDER BY id"
            ).fetchall()
        finally:
            conn.close()
        return [
            {
                "id": r[0],
                "incident_id": r[1],
                "kind": r[2],
                "actor": r[3],
                "role": r[4],
                "rationale": r[5],
                "created_at": r[6],
                "rule": json.loads(r[7]) if r[7] else None,
            }
            for r in rows
        ]

    def rules(self) -> list[LearnedRule]:
        return [
            LearnedRule.from_dict(c["id"], c["rationale"], c["rule"]) for c in self.corrections() if c["rule"]
        ]

    # ------------------------------------------------------------ calibration
    def add_calibration(self, *, seed: int | None, label: str, results: dict, at: datetime) -> str:
        conn = connect(self.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            rid = _next_id(conn, "calibration_runs", "CAL")
            conn.execute(
                "INSERT INTO calibration_runs(id, seed, started_at, results_json, label) VALUES (?,?,?,?,?)",
                (rid, seed, iso(at), json.dumps(results, default=str), label),
            )
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()
        return rid

    def calibrations(self) -> list[dict]:
        conn = connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT id, seed, started_at, results_json, label FROM calibration_runs ORDER BY id DESC"
            ).fetchall()
        finally:
            conn.close()
        return [
            {"id": r[0], "seed": r[1], "started_at": r[2], "label": r[4], **json.loads(r[3])} for r in rows
        ]
