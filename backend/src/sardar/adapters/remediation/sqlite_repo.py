"""SQLite RemediationRepo (Ebratul's tables, migrations/30_ebratul_remediation.sql).

Same database file as the event store; one short connection per call (WAL, busy_timeout), so both API
instances and the worker share plans, approvals, idempotency keys and the autonomy policy.
"""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from sardar.adapters.store.migrate import connect
from sardar.domain.codec import from_dict, iso, parse_dt, to_jsonable
from sardar.domain.remediation.ports import ApprovalRow, KeyRow, RunInfo, SafetySnapshot, StoredPlan
from sardar.domain.types import Action, ChangeEvent, Plan


def snapshot_to_doc(s: SafetySnapshot) -> dict:
    return to_jsonable(s)


def snapshot_from_doc(doc: dict) -> SafetySnapshot:
    return SafetySnapshot(
        run=from_dict(RunInfo, doc["run"]),
        changes=tuple(from_dict(ChangeEvent, c) for c in doc.get("changes") or []),
        controllers=tuple(doc.get("controllers") or []),
        sync_windows=tuple(doc.get("sync_windows") or []),
        emergency_pattern=doc.get("emergency_pattern"),
        remediation_attempts=tuple(doc.get("remediation_attempts") or []),
        context=doc.get("context") or {},
    )


class SqliteRemediationRepo:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = connect(self.db_path)
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")

    # ------------------------------------------------------------------ plans
    def save_plan(self, stored: StoredPlan) -> None:
        p = stored.plan
        with self._tx() as conn:
            conn.execute(
                "INSERT INTO plans(id, incident_id, edited_from, primary_action_id, created_by, created_at, "
                "doc_json, snapshot_json, ladder_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (p.id, p.incident_id, p.edited_from, stored.primary_action_id, p.created_by, iso(p.created_at),
                 json.dumps(to_jsonable(p)), json.dumps(snapshot_to_doc(stored.snapshot)),
                 json.dumps(to_jsonable(stored.ladder))),
            )
            for a in p.actions:
                conn.execute("INSERT INTO actions(id, plan_id, incident_id, kind, target, doc_json) "
                             "VALUES (?, ?, ?, ?, ?, ?)",
                             (a.id, p.id, p.incident_id, a.kind, a.target, json.dumps(to_jsonable(a))))

    def _load(self, conn: sqlite3.Connection, row: tuple) -> StoredPlan:
        plan_id, primary, doc_json, snapshot_json, ladder_json = row
        plan = from_dict(Plan, json.loads(doc_json))
        actions = {r[0]: from_dict(Action, json.loads(r[1])) for r in
                   conn.execute("SELECT id, doc_json FROM actions WHERE plan_id = ?", (plan_id,))}
        plan.actions = [actions.get(a.id, a) for a in plan.actions]
        return StoredPlan(plan, primary, snapshot_from_doc(json.loads(snapshot_json)), json.loads(ladder_json))

    _PLAN_COLS = "id, primary_action_id, doc_json, snapshot_json, ladder_json"

    def get_plan(self, plan_id: str) -> StoredPlan | None:
        with self._conn() as conn:
            row = conn.execute(f"SELECT {self._PLAN_COLS} FROM plans WHERE id = ?", (plan_id,)).fetchone()
            return self._load(conn, row) if row else None

    def plans_for(self, incident_id: str) -> list[StoredPlan]:
        with self._conn() as conn:
            rows = conn.execute(f"SELECT {self._PLAN_COLS} FROM plans WHERE incident_id = ? "
                                "ORDER BY created_at, id", (incident_id,)).fetchall()
            return [self._load(conn, r) for r in rows]

    def update_action(self, plan_id: str, action: Action) -> None:
        with self._tx() as conn:
            conn.execute("UPDATE actions SET doc_json = ? WHERE id = ? AND plan_id = ?",
                         (json.dumps(to_jsonable(action)), action.id, plan_id))

    # ------------------------------------------------------------------ approvals
    def save_approval(self, row: ApprovalRow) -> None:
        with self._tx() as conn:
            conn.execute(
                "INSERT INTO approvals(action_id, incident_id, plan_id, args_digest, state, approver, role, "
                "rationale, requested_at, decided_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(action_id) DO UPDATE SET args_digest=excluded.args_digest, state=excluded.state, "
                "approver=excluded.approver, role=excluded.role, rationale=excluded.rationale, "
                "decided_at=excluded.decided_at",
                (row.action_id, row.incident_id, row.plan_id, row.args_digest, row.state, row.approver, row.role,
                 row.rationale, iso(row.requested_at), iso(row.decided_at) if row.decided_at else None),
            )

    @staticmethod
    def _approval(r: tuple) -> ApprovalRow:
        return ApprovalRow(r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], parse_dt(r[8]),
                           parse_dt(r[9]) if r[9] else None)

    _APPROVAL_COLS = ("action_id, incident_id, plan_id, args_digest, state, approver, role, rationale, "
                      "requested_at, decided_at")

    def approval(self, action_id: str) -> ApprovalRow | None:
        with self._conn() as conn:
            r = conn.execute(f"SELECT {self._APPROVAL_COLS} FROM approvals WHERE action_id = ?",
                             (action_id,)).fetchone()
        return self._approval(r) if r else None

    def approvals(self, state: str | None = None) -> list[ApprovalRow]:
        sql = f"SELECT {self._APPROVAL_COLS} FROM approvals"
        args: tuple = ()
        if state:
            sql += " WHERE state = ?"
            args = (state,)
        with self._conn() as conn:
            rows = conn.execute(sql + " ORDER BY requested_at", args).fetchall()
        return [self._approval(r) for r in rows]

    # ------------------------------------------------------------------ idempotency
    def claim_key(self, key: str, action_id: str, incident_id: str, at: datetime) -> bool:
        with self._tx() as conn:
            cur = conn.execute("INSERT OR IGNORE INTO idempotency_keys(key, action_id, incident_id, state, created_at) "
                               "VALUES (?, ?, ?, 'claimed', ?)", (key, action_id, incident_id, iso(at)))
            return cur.rowcount == 1

    @staticmethod
    def _key(r: tuple) -> KeyRow:
        return KeyRow(r[0], r[1], r[2], r[3], json.loads(r[4]) if r[4] else None, r[5], parse_dt(r[6]))

    _KEY_COLS = "key, action_id, incident_id, state, result_json, first_event_id, created_at"

    def get_key(self, key: str) -> KeyRow | None:
        with self._conn() as conn:
            r = conn.execute(f"SELECT {self._KEY_COLS} FROM idempotency_keys WHERE key = ?", (key,)).fetchone()
        return self._key(r) if r else None

    def finish_key(self, key: str, result: dict, first_event_id: str | None) -> None:
        with self._tx() as conn:
            conn.execute("UPDATE idempotency_keys SET state = 'done', result_json = ?, first_event_id = ? "
                         "WHERE key = ?", (json.dumps(to_jsonable(result)), first_event_id, key))

    def release_key(self, key: str) -> None:
        with self._tx() as conn:
            conn.execute("DELETE FROM idempotency_keys WHERE key = ? AND state = 'claimed'", (key,))

    def keys_for(self, incident_id: str) -> list[KeyRow]:
        with self._conn() as conn:
            rows = conn.execute(f"SELECT {self._KEY_COLS} FROM idempotency_keys WHERE incident_id = ? "
                                "ORDER BY created_at, rowid", (incident_id,)).fetchall()
        return [self._key(r) for r in rows]

    def applied_since(self, since: datetime) -> int:
        with self._conn() as conn:
            rows = conn.execute("SELECT result_json FROM idempotency_keys WHERE state = 'done' AND created_at >= ?",
                                (iso(since),)).fetchall()
        count = 0
        for (doc,) in rows:
            r = json.loads(doc) if doc else {}
            if r.get("outcome") == "applied" and r.get("kind") not in (None, "escalate", "ask_operator"):
                count += 1
        return count

    def applied_keys(self, since: datetime) -> list[KeyRow]:
        """Done keys whose step was applied, oldest first (the controller-revert tick reads them)."""
        with self._conn() as conn:
            rows = conn.execute(f"SELECT {self._KEY_COLS} FROM idempotency_keys WHERE state = 'done' "
                                "AND created_at >= ? ORDER BY created_at, rowid", (iso(since),)).fetchall()
        return [k for k in map(self._key, rows) if (k.result or {}).get("outcome") == "applied"]

    # ------------------------------------------------------------------ autonomy policy
    def load_policy(self) -> dict:
        with self._conn() as conn:
            r = conn.execute("SELECT state_json FROM autonomy_state WHERE id = 1").fetchone()
        return json.loads(r[0]) if r else {}

    def save_policy(self, state: dict) -> None:
        from datetime import UTC
        from datetime import datetime as dt
        with self._tx() as conn:
            conn.execute("INSERT INTO autonomy_state(id, state_json, updated_at) VALUES (1, ?, ?) "
                         "ON CONFLICT(id) DO UPDATE SET state_json=excluded.state_json, updated_at=excluded.updated_at",
                         (json.dumps(to_jsonable(state)), iso(dt.now(UTC))))

    # ------------------------------------------------------------------ sagas (R11)
    def save_saga(self, saga: dict, at: datetime) -> None:
        with self._tx() as conn:
            conn.execute(
                "INSERT INTO sagas(id, incident_id, action_id, status, updated_at, doc_json) VALUES (?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET status=excluded.status, updated_at=excluded.updated_at, "
                "doc_json=excluded.doc_json",
                (saga["id"], saga["incident_id"], saga["action_id"], saga["status"], iso(at),
                 json.dumps(to_jsonable(saga))))

    def saga_for_action(self, action_id: str) -> dict | None:
        with self._conn() as conn:
            r = conn.execute("SELECT doc_json FROM sagas WHERE action_id = ?", (action_id,)).fetchone()
        return json.loads(r[0]) if r else None

    def sagas_waiting(self) -> list[dict]:
        """Merged revert PRs whose controller sync a deny window is holding."""
        with self._conn() as conn:
            rows = conn.execute("SELECT doc_json FROM sagas WHERE status = 'waiting_sync' ORDER BY rowid").fetchall()
        return [json.loads(r[0]) for r in rows]

    def sagas_for(self, incident_id: str) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute("SELECT doc_json FROM sagas WHERE incident_id = ? ORDER BY rowid",
                                (incident_id,)).fetchall()
        return [json.loads(r[0]) for r in rows]

