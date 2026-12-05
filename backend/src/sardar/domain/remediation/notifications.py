"""Who hears about what (Observer). Owner: Ebratul.

The incident's history is the source of truth. A relay reads new events in order and hands each one to
`NotificationHub.publish`; the hub decides whether the event is worth telling a human about, renders one
`Notice` for it, and passes that to every subscriber (CONTRACTS `Notification` port: in-app inbox and a
structured log line). Subscribers are isolated: one failing never stops the others or the relay.

Only events a human must act on or should know about become notices; the rest (indicators, agent steps,
status bookkeeping) stay in the history. Wording is plain and names the guard, the reason and the person.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from sardar.domain.events import DomainEvent
from sardar.domain.events import EventType as E

ACTION = "action"      # a human has to decide or do something
WARNING = "warning"    # something went wrong or was stopped
INFO = "info"          # good to know


@dataclass(frozen=True)
class Notice:
    event_id: str
    seq: int | None
    incident_id: str | None
    type: str
    level: str           # action | warning | info
    title: str
    body: str
    actor: str
    at: str
    link: str | None     # path in the UI


class Subscriber(Protocol):
    def notify(self, notice: Notice) -> None: ...


def _p(event: DomainEvent, key: str, default: Any = "") -> Any:
    value = (event.payload or {}).get(key)
    return default if value is None else value


def _kind_target(event: DomainEvent) -> str:
    kind, target = _p(event, "kind"), _p(event, "target")
    return f"{kind} on {target}" if kind and target else kind or target or "a step"


def _verification_note(event: DomainEvent) -> str:
    return str((_p(event, "verification", {}) or {}).get("note") or "")


def _approval_body(event: DomainEvent) -> str:
    """Why a human is asked: the guards' reasons, else the holds, else the request's own reason."""
    reasons = [str(r) for r in _p(event, "reasons", []) if r]
    if reasons:
        return "; ".join(reasons)
    holds = [str(h) for h in _p(event, "holds", []) if h]
    if holds:
        return f"held by {', '.join(holds)}"
    return str(_p(event, "reason") or _p(event, "note") or "a named human decides this step")


def _undo_title(event: DomainEvent) -> str:
    ok = all(c.get("ok") for c in _p(event, "compensations", []) or [])
    return f"{'Rolled back' if ok else 'Roll back failed'}: {_kind_target(event)}"


# type -> (level, title(event), body(event), tab)
RULES: dict[str, tuple[str, Callable[[DomainEvent], str], Callable[[DomainEvent], str], str]] = {
    E.INCIDENT_DETECTED: (INFO, lambda e: f"New incident on {_p(e, 'service', 'a service')}",
                          lambda e: str(_p(e, "summary") or _p(e, "signature")), "summary"),
    E.SEVERITY_CHANGED: (INFO, lambda e: f"Severity now {_p(e, 'to') or _p(e, 'severity')}",
                         lambda e: str(_p(e, "reason") or _p(e, "severity_reason")), "impact"),
    E.APPROVAL_REQUESTED: (ACTION, lambda e: f"Approval needed: {_kind_target(e)}", _approval_body, "plan"),
    E.APPROVAL_TIMED_OUT: (WARNING, lambda e: f"Approval timed out: {_kind_target(e)}",
                           lambda e: "nobody decided in time; the incident is escalated, never auto-approved", "plan"),
    E.ACTION_REFUSED: (WARNING, lambda e: f"Refused: {_kind_target(e)}",
                       lambda e: f"{_p(e, 'guard')}: {_p(e, 'message') or _p(e, 'error')}", "plan"),
    E.ACTION_FAILED: (WARNING, lambda e: (f"{_p(e, 'controller', 'Controller')} reverted {_kind_target(e)}"
                                          if _p(e, "reason") == "controller_revert" else f"Step failed: {_kind_target(e)}"),
                      lambda e: str(_p(e, "message")), "plan"),
    E.SAGA_COMPENSATED: (WARNING, lambda e: (_undo_title(e) if _p(e, "direct") else "Revert PR stopped and compensated"),
                         lambda e: str(_p(e, "reason")), "plan"),
    E.INCIDENT_ESCALATED: (ACTION, lambda e: ("Stopped by a human" if _p(e, "stopped") else
                                              "Stuck step escalated" if _p(e, "stuck") else "Escalated to a human"),
                           lambda e: str(_p(e, "reason")), "plan"),
    E.VERIFICATION_FAILED: (WARNING, lambda e: "Recovery not verified", _verification_note, "verify"),
    E.RECOVERY_VERIFIED: (ACTION, lambda e: "Recovery verified: ready to close", _verification_note, "verify"),
    E.CLOSURE_REFUSED: (WARNING, lambda e: "Closure refused", lambda e: str(_p(e, "reason")), "verify"),
    E.INCIDENT_RESOLVED: (INFO, lambda e: "Incident resolved", lambda e: str(_p(e, "recovery_note")), "summary"),
    E.KILL_SWITCH_TOGGLED: (WARNING, lambda e: f"Kill switch turned {'on' if _p(e, 'to') else 'off'}",
                            lambda e: str(_p(e, "reason")), ""),
    E.AUTONOMY_CHANGED: (INFO, lambda e: f"Autonomy {_p(e, 'scope', 'global')}: {_p(e, 'from')} to {_p(e, 'to')}",
                         lambda e: str(_p(e, "reason")), ""),
}


def render(event: DomainEvent) -> Notice | None:
    rule = RULES.get(event.type)
    if rule is None:
        return None
    level, title, body, tab = rule
    incident = event.entity_id if event.entity_type == "incident" else None
    link = f"/incidents/{incident}#{tab}" if incident else "/controls"
    return Notice(event_id=event.id, seq=event.seq, incident_id=incident, type=event.type, level=level,
                  title=title(event), body=body(event), actor=event.actor, at=event.ts.isoformat(), link=link)


class NotificationHub:
    """Observer: subscribers register once; every rendered notice goes to each of them."""

    def __init__(self, subscribers: list[Subscriber] | tuple = (), on_error: Callable[[str, Exception], None] | None = None):
        self.subscribers = list(subscribers)
        self.on_error = on_error or (lambda name, exc: None)

    def subscribe(self, subscriber: Subscriber) -> None:
        self.subscribers.append(subscriber)

    def publish(self, event: DomainEvent) -> Notice | None:
        try:
            notice = render(event)
        except Exception as exc:  # noqa: BLE001 - one odd event is skipped, it never blocks the ones after it
            self.on_error(f"render {event.type} {event.id}", exc)
            return None
        if notice is None:
            return None
        for sub in self.subscribers:
            try:
                sub.notify(notice)
            except Exception as exc:  # noqa: BLE001 - one subscriber never blocks the others
                self.on_error(type(sub).__name__, exc)
        return notice
