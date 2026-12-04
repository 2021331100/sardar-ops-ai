"""Shared domain types. Code form of CONTRACTS.md §3 - names and meanings must match it exactly.

Owner: Sagor. Fields may be added (via CONTRACTS.md first); existing names and meanings never change.
Standard library only (see tests/test_architecture.py).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum, IntEnum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sardar.domain.events import DomainEvent


class Severity(str, Enum):
    SEV_1 = "SEV-1"
    SEV_2 = "SEV-2"
    SEV_3 = "SEV-3"
    UNATTRIBUTED = "UNATTRIBUTED"


class Status(str, Enum):
    DETECTED = "DETECTED"
    ATTRIBUTING = "ATTRIBUTING"
    ATTRIBUTED = "ATTRIBUTED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    PLANNING = "PLANNING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    EXECUTING = "EXECUTING"
    VERIFYING = "VERIFYING"
    RESOLVED = "RESOLVED"
    ESCALATED = "ESCALATED"


class Autonomy(str, Enum):
    L0 = "L0"
    L1 = "L1"
    L2 = "L2"
    L3 = "L3"


class LadderLevel(IntEnum):
    RETRY_WITH_BACKOFF = 1
    REFRESH = 2
    CIRCUIT_BREAK = 3
    FALL_BACK = 4
    ROLL_BACK = 5
    QUARANTINE = 6
    ESCALATE = 7


class IdempotencyClass(str, Enum):
    IDEMPOTENT = "idempotent"
    NON_IDEMPOTENT = "non-idempotent"
    IRREVERSIBLE = "irreversible"


class EvidenceKind(str, Enum):
    METRIC = "metric"
    LOG = "log"
    SPAN = "span"
    CHANGE = "change"
    QUERY = "query"


@dataclass(frozen=True)
class ScenarioRun:
    id: str
    scenario: str
    seed: int | None
    reading: str
    window_start: datetime
    window_end: datetime
    sim_now: datetime  # every "how many minutes ago" calculation uses sim_now


@dataclass(frozen=True)
class RequestObservation:
    id: str
    run_id: str
    ts: datetime
    route: str
    service: str
    outcome: str
    attempt_number: int
    is_canary: bool
    mesh_rejected: bool
    latency_ms: int
    request_key: str | None = None  # joins the attempts of one user request


@dataclass(frozen=True)
class MetricSample:
    id: str
    run_id: str
    name: str
    labels: dict[str, str]
    window_start: datetime
    window_end: datetime
    value: float | None  # None = scrape gap


@dataclass(frozen=True)
class LogLine:
    id: str
    run_id: str
    ts: datetime
    service: str
    level: str
    message: str
    trace_id: str | None
    attrs: dict[str, Any]  # response_flags, reporter, request_id, upstream_cluster ...


@dataclass(frozen=True)
class Span:
    id: str
    run_id: str
    trace_id: str
    span_id: str
    parent_span_id: str | None
    service: str
    kind: str
    status_code: str
    attributes: dict[str, Any]


@dataclass(frozen=True)
class ChangeEvent:
    id: str
    run_id: str
    source: str  # git | gitops | k8s_audit | feature_flag
    at: datetime
    repo: str | None
    path: str | None
    object_kind: str | None
    object_name: str | None
    field: str | None
    previous: str | None
    current: str | None
    sha: str | None
    author: str | None
    merged_by: str | None
    actor_type: str  # human | bot | service_account | unknown
    message: str | None
    is_emergency: bool
    change_record: str | None
    merged_at: datetime | None
    synced_at: datetime | None
    raw: dict


@dataclass(frozen=True)
class EvidenceRef:
    kind: EvidenceKind
    id: str  # must exist in the store (Omi's output guardrail checks this)
    query: str | None = None
    note: str = ""


# ---------- Observe (Milon) ----------
@dataclass(frozen=True)
class ExclusionResult:
    rule_id: str
    explanation: str
    removed: int
    sli_without_rule: float


@dataclass(frozen=True)
class TierResult:
    tier: int
    long_window: str
    short_window: str
    threshold: float
    long_burn: float | None
    short_burn: float | None
    firing: bool
    assumption: str | None


@dataclass(frozen=True)
class SliReport:
    service: str
    run_id: str
    path: str  # "request" | "metric"
    objective: float
    window_days: int
    budgeting_method: str
    total: int
    good: int
    bad: int
    sli: float
    error_rate: float
    raw_total: int
    raw_bad: int
    raw_error_rate: float
    single_window_burn: float
    tiers: list[TierResult]
    exclusions: list[ExclusionResult]
    budget_total: float
    budget_consumed: float
    budget_remaining_ratio: float
    page: bool
    evidence: list[EvidenceRef]
    computed_at: datetime
    config_version: str


@dataclass(frozen=True)
class Anomaly:
    run_id: str
    service: str
    kind: str  # availability | latency | merchant | no_data | pod | canary
    signature: str  # dedup key (same signature = same incident)
    detected_at: datetime
    sli: SliReport | None
    detail: dict


# ---------- Impact (Milon) ----------
@dataclass(frozen=True)
class Impact:
    affected_services: list[str]
    affected_routes: list[str]
    affected_pods: list[str]
    user_visible_requests: int
    user_visible_errors: int
    user_visible_rate: float
    internal_attempts: int
    internal_errors: int
    internal_rate: float
    amplification: float | None
    amplification_counters: dict[str, float]
    severity: Severity
    severity_reason: str
    evidence: list[EvidenceRef]


# ---------- Attribute (Omi) ----------
@dataclass(frozen=True)
class Candidate:
    object_ref: str  # "DestinationRule/ledger-service"
    field: str
    previous: str | None
    current: str | None
    change_event_id: str | None
    source: str
    mechanism: str  # "UO pool overflow at reporter=source"
    rank: int
    reason: str
    evidence: list[EvidenceRef]


@dataclass(frozen=True)
class RuledOut:
    description: str
    reason: str
    evidence: list[EvidenceRef]


@dataclass(frozen=True)
class Attribution:
    verdict: str  # "attributed" | "declined" | "needs_choice"
    cause: Candidate | None
    candidates: list[Candidate]
    ruled_out: list[RuledOut]
    failure_mode: str | None  # pool_overflow | host_ejection | deadline | upstream_error | rate_limited | none
    intent: str | None  # mistake | deliberate_mitigation | unknown
    intent_reason: str | None
    missing_evidence: list[str]
    unknowns: list[str]
    narrative: str
    injection_flags: list[EvidenceRef]
    sources_searched: list[str]
    produced_by: str  # llm | rules | fault
    review_state: str = "unconfirmed"  # unconfirmed | confirmed | corrected (decision state, kept separate)


# ---------- Decide / Remediate (Ebratul) ----------
@dataclass(frozen=True)
class GateDecision:
    guard: str
    verdict: str  # allow | refuse | require_approval
    reason: str
    detail: dict


@dataclass
class Action:
    id: str
    plan_id: str
    ladder_level: LadderLevel
    kind: str  # e.g. "roll_back"
    target: str
    args: dict
    idempotency_class: IdempotencyClass
    reversible: bool
    reversibility_note: str
    blast_radius: str
    required_autonomy: Autonomy
    requires_approval: bool
    approval_state: str  # not_required | pending | approved | rejected | timed_out
    gate: list[GateDecision]
    undo: dict | None


@dataclass
class Plan:
    id: str
    incident_id: str
    actions: list[Action]
    created_by: str
    edited_from: str | None
    created_at: datetime


@dataclass(frozen=True)
class ActionCommand:
    incident_id: str
    plan_id: str
    action_id: str
    actor: str
    role: str
    idempotency_key: str
    dry_run: bool = False


@dataclass(frozen=True)
class ActionResult:
    action_id: str
    outcome: str  # applied | replayed | refused | failed | dry_run
    before: dict
    after: dict
    message: str
    original_event_id: str | None


@dataclass(frozen=True)
class Verification:
    incident_id: str
    cause_removed: bool
    symptom_resolved: bool
    hold_seconds: int
    sli_before: float
    sli_after: float
    recovered: bool
    note: str
    recorded_at: datetime


# ---------- Incident (Sagor; built from the projection) ----------
@dataclass
class Incident:
    id: str
    run_id: str
    service: str
    summary: str
    signature: str
    status: Status
    severity: Severity
    severity_reason: str
    autonomy: Autonomy
    sli: SliReport | None
    impact: Impact | None
    attribution: Attribution | None
    plan_ids: list[str]
    verification: Verification | None
    budget_consumed: float | None
    opened_at: datetime
    closed_at: datetime | None
    recurrence_of: str | None
    version: int


# ---------- Agent (Omi) ----------
@dataclass(frozen=True)
class TrajectoryStep:
    incident_id: str
    step: int
    stage: str
    input_digest: str
    reasoning_summary: str
    tool: str | None
    args: dict
    result_digest: str
    guardrails: list[GateDecision]
    duration_ms: int
    tokens_in: int
    tokens_out: int
    at: datetime


@dataclass(frozen=True)
class ReasoningResult:
    raw_text: str
    parsed: dict | None
    model: str
    tokens_in: int
    tokens_out: int
    error: str | None  # "timeout" | "breaker_open" | "malformed" | None


# ---------- Pipeline (Sagor) ----------
@dataclass
class PipelineContext:
    run: ScenarioRun
    incident: Incident | None
    anomaly: Anomaly | None
    sli: SliReport | None = None
    impact: Impact | None = None
    attribution: Attribution | None = None
    plan: Plan | None = None
    results: list[ActionResult] = field(default_factory=list)
    verification: Verification | None = None


@dataclass(frozen=True)
class StageResult:
    proceed: bool
    reason: str
    events: list[DomainEvent]
