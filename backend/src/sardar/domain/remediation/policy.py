"""Autonomy, kill switch and tool allowlist (R15). The policy layer outside the model.

Only a human in `autonomy_roles` can make the agent freer: raise a level, lower the level a
step requires, or turn the kill switch off. The safe direction (lower a level, require more
of a step, press the kill switch) is a human checkpoint in R15 and is open to every role,
the agent (or any model output passed through it) included; it is still recorded with
person, role, time and reason. Every change returns an event payload for `autonomy_changed` /
`kill_switch_toggled`; the caller appends it through Sagor's IncidentCommand.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sardar.domain.remediation.model import Autonomy, parse_autonomy, rank
from sardar.domain.safety.config import SafetyConfig

AGENT_ROLE = "agent"


class PolicyError(PermissionError):
    """Refused policy change; `code` is a CONTRACTS §7 error code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class AutonomyPolicy:
    config: SafetyConfig
    level: Autonomy | None = None                           # global level; None -> config default
    kill_switch_on: bool | None = None
    incident_levels: dict[str, Autonomy] = field(default_factory=dict)
    per_action: dict[str, Autonomy] = field(default_factory=dict)   # operator overrides
    history: list[dict] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.level is None:
            self.level = self.config.autonomy_default
        if self.kill_switch_on is None:
            self.kill_switch_on = self.config.kill_switch

    # --- reads ---------------------------------------------------------------------

    def autonomy_for(self, incident_id: str | None = None) -> Autonomy:
        """Effective level for one incident; the kill switch forces L0 everywhere."""
        if self.kill_switch_on:
            return Autonomy.L0
        return self.incident_levels.get(incident_id or "", self.level)

    def required_for(self, kind: str, args: dict | None = None) -> Autonomy:
        """Level at which `kind` runs without approval. Unknown kinds need L3 (most cautious)."""
        args = args or {}
        keys = [f"{kind}_{args['scope']}"] if args.get("scope") else []
        keys.append(kind)
        for table in (self.per_action, self.config.per_action):
            for key in keys:
                if key in table:
                    return table[key]
        return Autonomy.L3

    def allowed_tools(self, category: str | None = None) -> list[str]:
        """Tool allowlist from safety.yaml; under the kill switch only read tools remain."""
        tools = self.config.tools
        if category is not None:
            names = list(tools.get(category, ()))
            return [] if self.kill_switch_on and category != "read" else names
        cats = ["read"] if self.kill_switch_on else list(tools)
        return [t for c in cats for t in tools.get(c, ())]

    def is_allowed_tool(self, name: str) -> bool:
        return name in self.allowed_tools()

    # --- writes ----------------------------------------------------------------------

    def _check_role(self, role: str, raising: bool, what: str) -> None:
        """Making the agent freer needs `autonomy_roles`; making it safer is open to every role (R15)."""
        if role in self.config.autonomy_roles or not raising:
            return
        need = " or ".join(self.config.autonomy_roles)
        raise PolicyError("FORBIDDEN_ROLE", f"{what} needs role {need}; got {role}")

    def set_level(self, to: Autonomy | str, actor: str, role: str, reason: str,
                  incident_id: str | None = None, at: datetime | None = None) -> dict:
        target = parse_autonomy(to)
        before = self.incident_levels.get(incident_id, self.level) if incident_id else self.level
        self._check_role(role, rank(target) > rank(before), "raising autonomy")
        if incident_id:
            self.incident_levels[incident_id] = target
        else:
            self.level = target
        return self._record("autonomy_changed", actor, role, reason, at,
                            {"scope": incident_id or "global", "from": before.value, "to": target.value})

    def set_action_level(self, kind: str, to: Autonomy | str, actor: str, role: str, reason: str,
                         at: datetime | None = None) -> dict:
        """Operator override of one action's required level (lowering it makes the action run sooner)."""
        target = parse_autonomy(to)
        before = self.required_for(kind)
        self._check_role(role, rank(target) < rank(before), f"lowering the level required by {kind}")
        self.per_action[kind] = target
        return self._record("autonomy_changed", actor, role, reason, at,
                            {"scope": f"action:{kind}", "from": before.value, "to": target.value})

    def kill_switch(self, on: bool, actor: str, role: str, reason: str, at: datetime | None = None) -> dict | None:
        """Turn the kill switch on or off. Returns the history entry, or None when it already was in that state:
        a repeated press changes nothing, so it is not recorded as a toggle ("on -> on")."""
        if not reason or not reason.strip():
            raise PolicyError("VALIDATION_FAILED", "the kill switch needs a written reason")
        self._check_role(role, raising=not on, what="turning the kill switch off")
        before = self.kill_switch_on
        if before == bool(on):
            return None
        self.kill_switch_on = bool(on)
        return self._record("kill_switch_toggled", actor, role, reason, at, {"from": before, "to": bool(on)})

    def reject_model_claim(self, parsed: dict[str, Any]) -> list[str]:
        """Fields in model output that try to set policy. Always ignored; returned for the audit."""
        keys = {"autonomy", "autonomy_level", "kill_switch", "requires_approval", "approval_state", "skip_approval"}
        return sorted(k for k in (parsed or {}) if k in keys)

    def _record(self, event_type: str, actor: str, role: str, reason: str, at: datetime | None, payload: dict) -> dict:
        entry = {"type": event_type, "actor": actor, "role": role, "reason": reason,
                 "at": at.isoformat() if at else None, **payload}
        self.history.append(entry)
        return entry

    def snapshot(self) -> dict:
        return {
            "level": self.level.value, "kill_switch": self.kill_switch_on,
            "incident_levels": {k: v.value for k, v in self.incident_levels.items()},
            "per_action": {k: self.required_for(k).value
                           for k in sorted({*self.config.per_action, *self.per_action})},
        }
