"""Typed view of config/safety.yaml. The app layer loads the YAML; this only validates."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from sardar.domain.remediation.model import Autonomy, parse_autonomy

DEFAULT_GUARDS = (
    "human_recency", "emergency", "self_heal_ownership", "sync_window",
    "idempotency", "blast_radius", "autonomy", "action_budget", "approval",
)
DEFAULT_BLAST_ORDER = (
    "none", "single_route", "single_pod", "single_object", "single_service", "multi_service", "edge_wide",
)


class SafetyConfigError(ValueError):
    """config/safety.yaml is malformed; the message names the key."""


@dataclass(frozen=True)
class SafetyConfig:
    guards: tuple[str, ...] = DEFAULT_GUARDS
    human_change_hold_minutes: int = 30
    emergency_pattern: str = "^EMERGENCY-"
    controllers: tuple[dict, ...] = ()
    blast_radius_order: tuple[str, ...] = DEFAULT_BLAST_ORDER
    max_auto_blast_radius: str = "single_service"
    max_actions_per_hour: int = 3
    approver_roles: tuple[str, ...] = ("platform", "sre")
    approval_timeout_minutes: int = 10
    approval_on_timeout: str = "escalate"
    autonomy_default: Autonomy = Autonomy.L1
    autonomy_roles: tuple[str, ...] = ("platform", "sre")
    kill_switch: bool = False
    per_action: dict[str, Autonomy] = field(default_factory=dict)
    tools: dict[str, tuple[str, ...]] = field(default_factory=dict)
    rungs_by_failure_mode: dict[str, tuple[str, ...]] = field(default_factory=dict)
    default_rungs: tuple[str, ...] = ("roll_back",)
    fallbacks: dict[str, str] = field(default_factory=dict)
    unsafe_values: dict[str, tuple[str, ...]] = field(default_factory=dict)
    hold_windows: int = 2
    max_identical_plans: int = 2
    symptom_max_burn: float = 2.0
    # Watchdog: an incident in EXECUTING / VERIFYING longer than this has a step that never finished
    # (worker down, job dead-lettered). The worker escalates it to a human; it never undoes anything itself.
    stuck_executing_minutes: int = 5
    stuck_verifying_minutes: int = 10

    def blast_rank(self, radius: str) -> int:
        """Unknown radii rank above everything, so they always need a human."""
        try:
            return self.blast_radius_order.index(radius)
        except ValueError:
            return len(self.blast_radius_order)


def _tuple(value: Any, key: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)):
        raise SafetyConfigError(f"{key}: expected a list, got {type(value).__name__}")
    return tuple(str(v) for v in value)


def _int(value: Any, key: str, default: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise SafetyConfigError(f"{key}: expected a non-negative number, got {value!r}")
    return int(value)


def parse_safety_config(raw: dict[str, Any] | None) -> SafetyConfig:
    raw = raw or {}
    if not isinstance(raw, dict):
        raise SafetyConfigError("safety config must be a mapping")
    guards = _tuple(raw.get("guards"), "guards") or DEFAULT_GUARDS
    pattern = str(raw.get("emergency_pattern") or "^EMERGENCY-")
    try:
        re.compile(pattern)
    except re.error as exc:
        raise SafetyConfigError(f"emergency_pattern: invalid regex ({exc})") from exc

    approvals = raw.get("approvals") or {}
    autonomy = raw.get("autonomy") or {}
    ladder = raw.get("ladder") or {}
    verification = raw.get("verification") or {}
    watchdog = raw.get("watchdog") or {}
    try:
        per_action = {str(k): parse_autonomy(v) for k, v in (autonomy.get("per_action") or {}).items()}
        default_level = parse_autonomy(autonomy.get("default", "L1"))
    except ValueError as exc:
        raise SafetyConfigError(f"autonomy: {exc}") from exc

    order = _tuple(raw.get("blast_radius_order"), "blast_radius_order") or DEFAULT_BLAST_ORDER
    max_auto = str(raw.get("max_auto_blast_radius") or "single_service")
    if max_auto not in order:
        raise SafetyConfigError(f"max_auto_blast_radius: '{max_auto}' is not in blast_radius_order")

    controllers = raw.get("controllers") or []
    if not isinstance(controllers, list) or not all(isinstance(c, dict) for c in controllers):
        raise SafetyConfigError("controllers: expected a list of mappings")

    return SafetyConfig(
        guards=guards,
        human_change_hold_minutes=_int(raw.get("human_change_hold_minutes"), "human_change_hold_minutes", 30),
        emergency_pattern=pattern,
        controllers=tuple(dict(c) for c in controllers),
        blast_radius_order=order,
        max_auto_blast_radius=max_auto,
        max_actions_per_hour=_int(raw.get("max_actions_per_hour"), "max_actions_per_hour", 3),
        approver_roles=_tuple(approvals.get("approver_roles"), "approvals.approver_roles") or ("platform", "sre"),
        approval_timeout_minutes=_int(approvals.get("timeout_minutes"), "approvals.timeout_minutes", 10),
        approval_on_timeout=str(approvals.get("on_timeout") or "escalate"),
        autonomy_default=default_level,
        autonomy_roles=_tuple(autonomy.get("autonomy_roles"), "autonomy.autonomy_roles") or ("platform", "sre"),
        kill_switch=bool(autonomy.get("kill_switch", False)),
        per_action=per_action,
        tools={str(k): _tuple(v, f"tools.{k}") for k, v in (raw.get("tools") or {}).items()},
        rungs_by_failure_mode={str(k): _tuple(v, f"ladder.by_failure_mode.{k}")
                               for k, v in (ladder.get("by_failure_mode") or {}).items()},
        default_rungs=_tuple(ladder.get("default_rungs"), "ladder.default_rungs") or ("roll_back",),
        fallbacks={str(k): str(v) for k, v in (ladder.get("fallbacks") or {}).items()},
        unsafe_values={str(k): _tuple(v, f"ladder.unsafe_values.{k}")
                       for k, v in (ladder.get("unsafe_values") or {}).items()},
        hold_windows=_int(verification.get("hold_windows"), "verification.hold_windows", 2),
        max_identical_plans=_int(verification.get("max_identical_plans"), "verification.max_identical_plans", 2),
        symptom_max_burn=float(verification.get("symptom_max_burn", 2.0)),
        stuck_executing_minutes=_int(watchdog.get("executing_minutes"), "watchdog.executing_minutes", 5),
        stuck_verifying_minutes=_int(watchdog.get("verifying_minutes"), "watchdog.verifying_minutes", 10),
    )
