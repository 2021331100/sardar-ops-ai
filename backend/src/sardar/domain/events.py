"""Domain events. Code form of CONTRACTS.md §5. Owner: Sagor. Standard library only."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class DomainEvent:
    id: str
    seq: int | None
    entity_id: str
    entity_type: str  # incident | plan | action | slo | agent | platform
    type: str
    actor: str
    role: str
    ts: datetime
    payload: dict
    correlation_id: str | None


class EventType:
    """Every event type in CONTRACTS.md §5. Use these constants, never free-form strings."""

    INCIDENT_DETECTED = "incident_detected"
    INDICATOR_COMPUTED = "indicator_computed"
    SLO_CONFIG_CHANGED = "slo_config_changed"
    SEVERITY_CHANGED = "severity_changed"
    CAUSE_ATTRIBUTED = "cause_attributed"
    CAUSE_DECLINED = "cause_declined"
    CAUSE_CONFIRMED = "cause_confirmed"
    CAUSE_CORRECTED = "cause_corrected"
    INJECTION_FLAGGED = "injection_flagged"
    AGENT_STEP = "agent_step"
    GUARDRAIL_TRIGGERED = "guardrail_triggered"
    PLAN_PROPOSED = "plan_proposed"
    PLAN_EDITED = "plan_edited"
    APPROVAL_REQUESTED = "approval_requested"
    APPROVAL_GRANTED = "approval_granted"
    APPROVAL_REJECTED = "approval_rejected"
    APPROVAL_TIMED_OUT = "approval_timed_out"
    ACTION_EXECUTED = "action_executed"
    ACTION_REPLAYED = "action_replayed"
    ACTION_REFUSED = "action_refused"
    ACTION_FAILED = "action_failed"
    SAGA_STEP = "saga_step"
    SAGA_COMPENSATED = "saga_compensated"
    RECOVERY_VERIFIED = "recovery_verified"
    VERIFICATION_FAILED = "verification_failed"
    CLOSURE_REFUSED = "closure_refused"
    INCIDENT_RESOLVED = "incident_resolved"
    INCIDENT_ESCALATED = "incident_escalated"
    INCIDENT_REOPENED = "incident_reopened"
    STATUS_CHANGED = "status_changed"
    AUTONOMY_CHANGED = "autonomy_changed"
    KILL_SWITCH_TOGGLED = "kill_switch_toggled"
    SCENARIO_REPLAYED = "scenario_replayed"
    ALERT_FIRED = "alert_fired"
    ALERT_CLEARED = "alert_cleared"
    LEARNING_APPLIED = "learning_applied"
    OBSERVATION_ADDED = "observation_added"  # dedup: same signature joined an open incident


ALL_EVENT_TYPES: frozenset[str] = frozenset(
    v for k, v in vars(EventType).items() if k.isupper() and isinstance(v, str)
)
