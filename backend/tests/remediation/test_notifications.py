"""Notifications (Observer over the event history): in-app inbox + structured log. Owner: Ebratul."""
from __future__ import annotations

import json
import logging
from datetime import UTC, datetime

from test_api_flow import AGENT, SRE, open_attributed, primary

from sardar.adapters.notification.in_app import InAppNotifier
from sardar.adapters.notification.log import LogNotifier
from sardar.adapters.remediation.jobs import notifications, notify_tick
from sardar.app import deps
from sardar.app.config import settings
from sardar.domain.events import DomainEvent
from sardar.domain.events import EventType as E
from sardar.domain.remediation.notifications import ACTION, NotificationHub, render


def _event(type_: str, payload: dict, entity: str = "INC-9", entity_type: str = "incident") -> DomainEvent:
    return DomainEvent("EV-1", 7, entity, entity_type, type_, "auto-agent", "agent",
                       datetime(2026, 12, 4, tzinfo=UTC), payload, None)


def test_only_events_a_human_should_hear_about_become_notices():
    notice = render(_event(E.APPROVAL_REQUESTED, {"kind": "roll_back", "target": "DestinationRule/x",
                                                  "holds": ["human_recency"], "reasons": ["changed 22 min ago"]}))
    assert notice.level == ACTION and notice.title == "Approval needed: roll_back on DestinationRule/x"
    assert notice.body == "changed 22 min ago" and notice.link == "/incidents/INC-9#plan"
    assert render(_event(E.AGENT_STEP, {"step": 1})) is None
    platform = render(_event(E.KILL_SWITCH_TOGGLED, {"to": True, "reason": "drill"}, "platform", "platform"))
    assert platform.title == "Kill switch turned on" and platform.incident_id is None and platform.link == "/controls"


def test_a_failing_subscriber_never_stops_the_others():
    got, errors = [], []

    class Broken:
        def notify(self, notice):
            raise RuntimeError("smtp down")

    class Keep:
        def notify(self, notice):
            got.append(notice)

    hub = NotificationHub([Broken(), Keep()], on_error=lambda name, exc: errors.append((name, str(exc))))
    hub.publish(_event(E.INCIDENT_ESCALATED, {"reason": "controller conflict"}))
    assert len(got) == 1 and errors == [("Broken", "smtp down")]


def test_log_notifier_writes_one_structured_line():
    records: list[logging.LogRecord] = []

    class Grab(logging.Handler):
        def emit(self, record):
            records.append(record)

    logger = logging.getLogger("sardar.notify")
    handler, level = Grab(), logger.level
    logger.addHandler(handler)   # direct: the app's logging config may stop propagation to the root
    logger.setLevel(logging.INFO)
    try:
        LogNotifier().notify(render(_event(E.RECOVERY_VERIFIED, {"verification": {"note": "recovered"}})))
    finally:
        logger.removeHandler(handler)
        logger.setLevel(level)
    doc = json.loads(records[-1].getMessage())
    assert doc["notification"]["title"] == "Recovery verified: ready to close"


def test_inbox_follows_the_history_once_and_marks_read(env):
    client, services = env
    inc = open_attributed(services, "F")
    plan = client.post(f"/api/incidents/{inc}/plans", headers=AGENT).json()["plan"]
    act = primary(plan)

    r = client.get("/api/notifications").json()
    titles = [n["title"] for n in r["items"]]
    assert f"Approval needed: {act['kind']} on {act['target']}" in titles
    assert r["unread"]["total"] == len(r["items"]) and r["unread"].get("action", 0) >= 1
    assert r["mode"] in ("in_app", "log")

    # the worker's tick and a second read deliver nothing twice
    notify_tick(deps.services())
    assert notifications(deps.services()).tick() == 0
    again = client.get("/api/notifications").json()
    assert [n["id"] for n in again["items"]] == [n["id"] for n in r["items"]]

    # a refusal is a warning on the same incident
    client.post(f"/api/incidents/{inc}/actions", headers=AGENT,
                json={"plan_id": plan["id"], "action_id": act["id"], "idempotency_key": "n-1", "dry_run": False})
    mine = client.get(f"/api/notifications?incident_id={inc}").json()["items"]
    assert mine[0]["level"] == "warning" and mine[0]["title"].startswith("Refused:")

    r = client.post("/api/notifications/read", headers=SRE, json={"ids": [mine[0]["id"]]})
    assert r.json()["marked"] == 1
    r = client.post("/api/notifications/read", headers=SRE, json={})
    assert r.json()["unread"]["total"] == 0
    row = InAppNotifier(settings().db_path).list(limit=1)[0]
    assert row["read_by"] == "sre-demo (sre)"
