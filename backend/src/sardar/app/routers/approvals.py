"""Approvals API (CONTRACTS §9). Owner: Ebratul.

POST /incidents/{id}/approvals {action_id, decision: approve|reject|escalate, rationale}
GET  /approvals?state=pending
GET  /notifications?unread&incident_id&limit   in-app notices (newest first) and unread counts by level
POST /notifications/read {ids?}                mark notices read (all unread when ids is omitted)
An approval covers one action with its exact args; changed args need a new approval. Only the roles in
safety.yaml `approvals.approver_roles` may decide (FORBIDDEN_ROLE otherwise). Timeouts escalate.
"""
from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from sardar.adapters.notification.in_app import InAppNotifier
from sardar.adapters.remediation.jobs import notification_mode, notifications
from sardar.app import deps
from sardar.app.config import settings
from sardar.app.routers.plans import Actor, Role, remediation, require_writable
from sardar.domain.codec import to_jsonable

log = logging.getLogger(__name__)
router = APIRouter(tags=["approvals"])


class ApprovalDecision(BaseModel):
    action_id: str
    decision: Literal["approve", "reject", "escalate"]
    rationale: str = Field(min_length=1)


@router.post("/incidents/{incident_id}/approvals")
def decide(incident_id: str, body: ApprovalDecision, x_role: Role, x_actor: Actor) -> dict:
    require_writable()
    return remediation().remediation.decide(incident_id, body.action_id, body.decision, body.rationale,
                                            x_actor, x_role)


@router.get("/approvals")
def list_approvals(state: Literal["pending", "approved", "rejected", "timed_out"] | None = "pending") -> list[dict]:
    svc = remediation().remediation
    if state == "pending":
        return svc.pending_approvals()
    return [to_jsonable(r) for r in svc.repo.approvals(state)]


# ---------------------------------------------------------------- notifications (Observer over the history)

@router.get("/notifications")
def list_notifications(unread: bool = False, incident_id: str | None = None, limit: int = 50) -> dict:
    """Catches the relay up first (cheap, idempotent), so the inbox is current even between worker ticks."""
    try:
        if deps.store().healthy():
            notifications(deps.services()).tick()
    except Exception:  # noqa: BLE001 - catching up is best effort; the worker's tick delivers the rest
        log.warning("notification catch-up failed; serving the inbox as it is", exc_info=True)
    inbox = InAppNotifier(settings().db_path)
    return {"items": inbox.list(unread=unread, incident_id=incident_id, limit=limit),
            "unread": inbox.unread_count(), "mode": notification_mode()}


class MarkRead(BaseModel):
    ids: list[int] | None = None


@router.post("/notifications/read")
def mark_notifications_read(body: MarkRead, x_role: Role, x_actor: Actor) -> dict:
    require_writable()
    inbox = InAppNotifier(settings().db_path)
    marked = inbox.mark_read(body.ids, f"{x_actor} ({x_role})", deps.services().clock.now())
    return {"marked": marked, "unread": inbox.unread_count()}
