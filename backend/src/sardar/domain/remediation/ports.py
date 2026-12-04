"""Ports owned by Decide/Remediate/Verify (Ebratul). Adapters live in sardar/adapters/remediation.

Sagor's `domain/ports.py` holds the shared ones (Remediation, AuditStore, IncidentCommand ...);
these are the extra seams this part needs and nobody else calls.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from sardar.domain.types import Action, ActionResult, Plan


@dataclass(frozen=True)
class RunInfo:
    """The scenario run an incident came from (a subset of ScenarioRun; Milon owns the full record)."""
    id: str
    scenario: str
    reading: str
    window_start: datetime
    window_end: datetime
    sim_now: datetime
    seed: int | None = None    # the fixture set the run was replayed from (None: the shipped set)


@dataclass(frozen=True)
class SafetySnapshot:
    """What the safety chain saw when the plan was made. Stored with the plan, so a later execute is
    judged against the same facts (sim time is frozen per run) plus the live approval/autonomy state."""
    run: RunInfo
    changes: tuple[Any, ...]                 # ChangeEvent-shaped objects
    controllers: tuple[dict, ...]
    sync_windows: tuple[dict, ...]
    emergency_pattern: str | None
    remediation_attempts: tuple[dict, ...] = ()
    context: dict = field(default_factory=dict)   # the fixture context, verbatim


@dataclass(frozen=True)
class StoredPlan:
    plan: Plan
    primary_action_id: str | None
    snapshot: SafetySnapshot
    ladder: dict                           # skipped rungs, excluded kinds, basis


@dataclass(frozen=True)
class ApprovalRow:
    action_id: str
    incident_id: str
    plan_id: str
    args_digest: str
    state: str                             # pending | approved | rejected | timed_out
    approver: str
    role: str
    rationale: str
    requested_at: datetime
    decided_at: datetime | None


@dataclass(frozen=True)
class KeyRow:
    key: str
    action_id: str
    incident_id: str
    state: str                             # claimed | done
    result: dict | None
    first_event_id: str | None
    created_at: datetime


class RunLookup(Protocol):
    def run(self, run_id: str) -> RunInfo: ...          # NotFound if unknown


class SafetyFeed(Protocol):
    def snapshot(self, run: RunInfo) -> SafetySnapshot: ...


class RemediationRepo(Protocol):
    # plans
    def save_plan(self, stored: StoredPlan) -> None: ...
    def get_plan(self, plan_id: str) -> StoredPlan | None: ...
    def plans_for(self, incident_id: str) -> list[StoredPlan]: ...       # oldest first
    def update_action(self, plan_id: str, action: Action) -> None: ...
    # approvals
    def save_approval(self, row: ApprovalRow) -> None: ...
    def approval(self, action_id: str) -> ApprovalRow | None: ...
    def approvals(self, state: str | None = None) -> list[ApprovalRow]: ...
    # idempotency
    def claim_key(self, key: str, action_id: str, incident_id: str, at: datetime) -> bool: ...  # False: taken
    def get_key(self, key: str) -> KeyRow | None: ...
    def finish_key(self, key: str, result: dict, first_event_id: str | None) -> None: ...
    def release_key(self, key: str) -> None: ...
    def keys_for(self, incident_id: str) -> list[KeyRow]: ...
    def applied_since(self, since: datetime) -> int: ...
    def applied_keys(self, since: datetime) -> list[KeyRow]: ...   # outcome applied, oldest first
    # autonomy / kill switch (shared by every API instance)
    def load_policy(self) -> dict: ...
    def save_policy(self, state: dict) -> None: ...


class ClusterFactory(Protocol):
    """Builds the Remediation port (CONTRACTS §4) for one run, e.g. the simulated cluster."""
    def for_run(self, snapshot: SafetySnapshot) -> Any: ...


class TelemetryProbe(Protocol):
    """Next post-remediation window for verify (Milon's sim telemetry behind it)."""
    def window(self, run: RunInfo, cluster: Any, index: int, applied_at: datetime | None,
               out_of_band: bool, load_shed: bool, fields: list | None = None) -> dict: ...
    # -> {"error_rate_before", "error_rate_after", "mode", "reason", "seconds", "observations": int}

    def objective(self, service: str) -> float: ...


def action_result_doc(result: ActionResult) -> dict:
    return {"action_id": result.action_id, "outcome": result.outcome, "before": result.before,
            "after": result.after, "message": result.message, "original_event_id": result.original_event_id}
