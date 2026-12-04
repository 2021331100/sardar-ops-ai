"""What the guards look at: the sim clock, the change stream, controllers and approvals.

Changes are read duck-typed with the field names of CONTRACTS §3 `ChangeEvent`
(`at`, `repo`, `path`, `object_kind`, `object_name`, `field`, `previous`, `current`,
`sha`, `author`, `merged_by`, `actor_type`, `message`, `is_emergency`, `change_record`),
so Omi's ChangeEventSource output can be passed straight in.

Every "how long ago" is measured from `sim_now`, never from the wall clock.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sardar.domain.remediation.model import Autonomy, GateDecision
from sardar.domain.safety.config import SafetyConfig

HUMAN = "human"

# Mirrors Omi's attribution/actors.py rule for the one field ChangeEvent does not
# classify (merged_by). Only an email-shaped principal counts as a human.
_EMAIL = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$", re.IGNORECASE)
_BOT = re.compile(r"\[bot\]|(^|[^a-z])bot($|[^a-z])|-bot@", re.IGNORECASE)


def looks_human(principal: str | None) -> bool:
    text = (principal or "").strip()
    return bool(text) and not _BOT.search(text) and bool(_EMAIL.match(text))


@dataclass(frozen=True)
class ApprovalRecord:
    """A human decision on one action with one set of args (changed args need a new approval)."""
    action_id: str
    args_digest: str
    state: str                # approved | rejected | timed_out | pending
    approver: str = ""
    role: str = ""
    rationale: str = ""
    at: datetime | None = None


def args_digest(kind: str, target: str, args: dict) -> str:
    blob = json.dumps({"kind": kind, "target": target, "args": args}, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class SafetyContext:
    sim_now: datetime
    changes: tuple[Any, ...] = ()
    controllers: tuple[dict, ...] = ()
    sync_windows: tuple[dict, ...] = ()
    emergency_pattern: str = "^EMERGENCY-"
    incident_autonomy: Autonomy = Autonomy.L1
    kill_switch: bool = False
    approval: ApprovalRecord | None = None
    actions_last_hour: int = 0
    actor: str = "auto-agent"
    role: str = "agent"
    # How a write action would reach the cluster: "apply" (out-of-band, simulated
    # cluster) or "git_pr" (revert PR that the controller then syncs).
    via: str = "apply"
    prior: tuple[GateDecision, ...] = field(default=())   # filled in by the chain

    @classmethod
    def for_run(cls, config: SafetyConfig, sim_now: datetime, changes: list[Any] | tuple[Any, ...],
                run_context: dict | None = None, **kw: Any) -> SafetyContext:
        """Fixture context wins over config defaults (controllers replace, not merge)."""
        run_context = run_context or {}
        controllers = run_context.get("controllers")
        return cls(
            sim_now=sim_now,
            changes=tuple(changes),
            controllers=tuple(controllers) if controllers is not None else config.controllers,
            sync_windows=tuple(run_context.get("sync_windows") or ()),
            emergency_pattern=str(run_context.get("declared_emergency_pattern") or config.emergency_pattern),
            kill_switch=kw.pop("kill_switch", config.kill_switch),
            incident_autonomy=kw.pop("incident_autonomy", config.autonomy_default),
            **kw,
        )


# --- objects and changes ---------------------------------------------------------

def parse_ref(target: str) -> tuple[str, str] | None:
    """"DestinationRule/ledger-service" -> ("destinationrule", "ledger-service")."""
    if not target or "/" not in target:
        return None
    kind, _, name = target.partition("/")
    return kind.strip().lower(), name.strip()


def touches(change: Any, target: str) -> bool:
    ref = parse_ref(target)
    kind, name = getattr(change, "object_kind", None), getattr(change, "object_name", None)
    return ref is not None and bool(kind) and bool(name) and (str(kind).lower(), str(name)) == ref


def changes_to(ctx: SafetyContext, target: str, until: datetime | None = None) -> list[Any]:
    """Changes to the target object up to `until` (default sim_now), oldest first."""
    until = until or ctx.sim_now
    found = [c for c in ctx.changes if touches(c, target) and getattr(c, "at", None) and c.at <= until]
    return sorted(found, key=lambda c: c.at)


def latest_per_field(changes: list[Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for c in changes:                      # oldest first, so the last one wins
        if getattr(c, "field", None) and getattr(c, "source", "git") != "gitops":
            out[c.field] = c
    return out


def minutes_between(earlier: datetime, later: datetime) -> float:
    return (later - earlier).total_seconds() / 60.0


# --- controllers -------------------------------------------------------------------

_DURATION = re.compile(r"(\d+)\s*([smhd])")
_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_duration(value: Any) -> int | None:
    """"10m" -> 600, "1h30m" -> 5400, 30 -> 30. None when unreadable."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).strip().lower()
    parts = _DURATION.findall(text)
    if not parts or _DURATION.sub("", text).strip():
        return None
    return sum(int(n) * _UNITS[u] for n, u in parts)


def _under(path: str | None, root: str) -> bool:
    if not path or not root:
        return False
    path, root = path.strip("/"), root.strip("/")
    return path == root or path.startswith(root + "/")


def object_location(changes: list[Any]) -> tuple[str | None, str | None]:
    """(repo, path) of the object from its most recent Git change that names one."""
    for c in reversed(changes):
        repo, path = getattr(c, "repo", None), getattr(c, "path", None)
        if repo or path:
            return repo, path
    return None, None


def owning_controllers(ctx: SafetyContext, changes: list[Any]) -> list[dict]:
    repo, path = object_location(changes)
    return [c for c in ctx.controllers
            if _under(repo, str(c.get("path", ""))) or _under(path, str(c.get("path", "")))]


def reconcile_behaviour(controller: dict) -> dict | None:
    """How (and how fast) a controller puts Git's value back. None: it does not."""
    self_heal = controller.get("self_heal")
    if self_heal is True:
        seconds = parse_duration(controller.get("revert_within_seconds"))
        return {"mode": "self_heal", "reverts_within_seconds": seconds if seconds is not None else 30,
                "backoff_seconds": list(controller.get("self_heal_backoff_seconds") or [])}
    if self_heal is None and controller.get("interval") is not None:
        seconds = parse_duration(controller.get("interval"))
        return {"mode": "interval", "reverts_within_seconds": seconds, "backoff_seconds": []}
    return None


# --- sync windows ------------------------------------------------------------------

def _zone(name: str) -> tzinfo | None:
    """An unknown zone makes the window unknown, and an unknown window never lifts a conflict."""
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return None


def _cron_daily(schedule: str) -> tuple[int, int] | None:
    """Only "M H * * *" is evaluated; anything else is reported as unknown."""
    fields = str(schedule).split()
    if len(fields) != 5 or fields[2:] != ["*", "*", "*"]:
        return None
    try:
        minute, hour = int(fields[0]), int(fields[1])
    except ValueError:
        return None
    return (minute, hour) if 0 <= minute < 60 and 0 <= hour < 24 else None


def window_state(window: dict, now: datetime) -> dict:
    """{"active": True|False|None, "until": datetime|None, "basis": str}."""
    when = _cron_daily(window.get("schedule", ""))
    duration = parse_duration(window.get("duration"))
    tz = _zone(str(window.get("timezone") or "UTC"))
    if when is None or duration is None or tz is None:
        hint = window.get("active_at_end")
        why = (f"time zone {window.get('timezone') or 'UTC'} is not available on this host (install the tzdata "
               f"package)" if tz is None and when is not None and duration is not None else "schedule not evaluable")
        return {"active": hint if isinstance(hint, bool) else None, "until": None,
                "basis": f"fixture flag active_at_end ({why})" if isinstance(hint, bool) else why}
    local = now.astimezone(tz)
    minute, hour = when
    for days_back in (0, 1):
        start = (local - timedelta(days=days_back)).replace(hour=hour, minute=minute, second=0, microsecond=0)
        end = start + timedelta(seconds=duration)
        if start <= local < end:
            return {"active": True, "until": end, "basis": f"{window.get('schedule')} for {window.get('duration')}"}
    return {"active": False, "until": None, "basis": f"{window.get('schedule')} for {window.get('duration')}"}


def active_deny_window(ctx: SafetyContext, controller: dict) -> dict | None:
    """An active deny window that stops this controller from syncing its app now."""
    for w in ctx.sync_windows:
        if str(w.get("kind", "")).lower() != "deny":
            continue
        if w.get("controller") and w.get("controller") != controller.get("name"):
            continue
        apps = w.get("applications") or ["*"]
        app = controller.get("app") or controller.get("name")
        if "*" not in apps and app not in apps:
            continue
        state = window_state(w, ctx.sim_now)
        if state["active"] is True:
            return {**state, "window": w}
    return None
