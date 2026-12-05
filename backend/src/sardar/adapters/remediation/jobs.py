"""Worker jobs and pipeline wiring for remediation (CONTRACTS §4 "Worker job"). Owner: Ebratul.

Sagor's worker imports this module (deps.JOB_MODULES) and picks up:
  execute_action  {incident_id, plan_id, action_id, idempotency_key, actor?, role?}
                  the automatic step after an all-allow plan; the key makes a redelivered job a replay
  verify          {incident_id, plan_id}
                  runs only while the incident is VERIFYING and not yet recovered, so a redelivered job
                  (or the Verify stage having already run) is a no-op, not a dead letter
  PERIODIC        approval timeouts -> escalate (never auto-approve), closing an open revert PR; steps stuck in
                  EXECUTING / VERIFYING past the watchdog limit -> escalate (nothing undone); merged
                  revert PRs waiting on a deny sync window -> sync and VERIFYING once it closes; controller
                  reverts of a direct fix
                  once a deny sync window closes (action_failed, reason controller_revert: alert #3);
                  notifications relay (event history -> in-app inbox + structured log, Observer)

`wire(services)` builds RemediationService + VerifyService once per database from Sagor's Services
bundle (store, command, clock, run_catalog). The API routers use the same function, and importing
this module registers it with the Decide/Remediate/Verify stages (the domain cannot import adapters).
"""
from __future__ import annotations

from typing import Any

from sardar.adapters.notification.relay import NotificationRelay, hub_for
from sardar.adapters.remediation.factory import Services as Remediation
from sardar.adapters.remediation.factory import build, fixtures_root
from sardar.adapters.remediation.fixture_feed import FixtureRunLookup
from sardar.domain.remediation import stage as remediation_stage

_wired: dict[str, Remediation] = {}


def wire(services: Any) -> Remediation:
    from sardar.app.config import load_yaml, settings  # lazy: app imports this module

    s = settings()
    key = str(s.db_path)
    if key not in _wired:
        _wired[key] = build(
            db_path=s.db_path, fixtures=fixtures_root(s.fixtures_dir, s.repo_root), safety_raw=load_yaml("safety"),
            slo_raw=load_yaml("slo"), command=services.command, store=services.store, clock=services.clock,
            runs=FixtureRunLookup(s.db_path, catalog=getattr(services, "run_catalog", None)),
            mode=remediation_mode, trace=saga_span, seed_root=seed_fixtures,
        )
    return _wired[key]


def seed_fixtures(seed: int) -> Any:
    """The fixture set a seeded replay was made from (Milon's replay.fixtures_root). It never generates:
    the replay already did, and a set that is not complete is NOT_FOUND, never another seed's data."""
    from sardar.adapters.ingest import replay  # lazy: app imports this module

    try:
        return replay.fixtures_root(seed, generate=False)
    except TypeError:   # replay.fixtures_root before `generate` existed: a replayed seed's set is already there
        return replay.fixtures_root(seed)


def saga_span(name: str, **attrs: Any) -> Any:
    """`saga.<step>` spans on the platform's own telemetry (R13; CONTRACTS.md span names)."""
    from sardar.app.telemetry import span  # lazy: app imports this module

    return span(name, **attrs)


def remediation_mode() -> str:
    """adapters.yaml ports.remediation, read on every plan (swap live): simulated | git_pr."""
    from sardar.app.config import load_yaml

    return str(((load_yaml("adapters") or {}).get("ports") or {}).get("remediation", "simulated"))


def execute_action(payload: dict, services: Any) -> None:
    wire(services).remediation.handle_execute_job(payload)


def verify(payload: dict, services: Any) -> None:
    w = wire(services)
    incident = w.remediation.command.get(payload["incident_id"])
    if w.verify.due(incident):
        w.verify.verify(incident.id)


def approval_timeouts(services: Any) -> None:
    wire(services).remediation.check_timeouts()


def stuck_steps(services: Any) -> None:
    """Watchdog: EXECUTING / VERIFYING past safety.yaml watchdog limits -> ESCALATED (never undone here)."""
    with saga_span("job.stuck_steps"):
        wire(services).remediation.check_stuck()


def waiting_syncs(services: Any) -> None:
    """A merged revert PR held by a deny sync window is synced once the window has closed."""
    with saga_span("job.waiting_syncs"):
        wire(services).remediation.retry_waiting_syncs()


def controller_reverts(services: Any) -> None:
    """A direct fix held only by a deny sync window is put back by the controller once it may sync again."""
    with saga_span("job.controller_reverts"):
        wire(services).remediation.check_controller_reverts()


def notification_mode() -> str:
    """adapters.yaml ports.notification: in_app (inbox + log line) | log (log line only)."""
    from sardar.app.config import load_yaml

    return str(((load_yaml("adapters") or {}).get("ports") or {}).get("notification", "in_app"))


def notifications(services: Any) -> NotificationRelay:
    """The relay from the event history to the notification subscribers (one per database)."""
    from sardar.app.config import settings  # lazy: app imports this module

    db = settings().db_path
    mode = notification_mode()
    key = (str(db), mode)
    if key not in _relays:
        _relays[key] = NotificationRelay(services.store, hub_for(mode, db), db)
    return _relays[key]


def notify_tick(services: Any) -> None:
    with saga_span("job.notifications"):
        notifications(services).tick()


_relays: dict[tuple[str, str], NotificationRelay] = {}

JOB_HANDLERS = {"execute_action": execute_action, "verify": verify}
PERIODIC = [approval_timeouts, waiting_syncs, controller_reverts, stuck_steps, notify_tick]

remediation_stage.register_wiring(wire)
