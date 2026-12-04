"""Platform operations: alert evaluation, own SLO, API instance heartbeats (R13, R17, §14B). Owner: Sagor.

Alerts are evaluated every `platform.alert_eval_seconds` by BOTH the worker (periodic hook) and every API
instance (background thread). Evaluation is a compare-and-set in the store, so one state change gives one
alert_fired / alert_cleared event however many evaluators saw it. The API side is what makes the
dead-man's switch work: a dead worker cannot report its own death.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta

from sardar.app.config import load_yaml, settings
from sardar.domain.alerts import AlertThresholds, PlatformSnapshot, evaluate, own_slos, percentile
from sardar.domain.events import EventType as E
from sardar.domain.types import Status

HEARTBEAT_SECONDS = 5.0  # API instance heartbeat; instance_stale_seconds (15) = 3 missed beats
REVERT_EVENTS = [E.ACTION_FAILED, E.SAGA_COMPENSATED]
ACTION_EVENTS = [E.ACTION_EXECUTED, E.ACTION_REPLAYED, E.ACTION_REFUSED, E.ACTION_FAILED]


def platform_settings() -> dict:
    cfg = load_yaml("adapters").get("platform", {}) or {}
    alerts = cfg.get("alerts", {}) or {}
    slo = cfg.get("own_slo", {}) or {}
    hb = float((load_yaml("adapters").get("worker", {}) or {}).get("heartbeat_seconds", 5))
    return {
        "alert_eval_seconds": float(cfg.get("alert_eval_seconds", 10)),
        "thresholds": AlertThresholds(
            stall_after_seconds=float(alerts.get("stall_after_seconds", 3 * hb)),
            queue_age_seconds=float(alerts.get("queue_age_seconds", 60)),
            revert_window_seconds=float(alerts.get("revert_window_seconds", 900)),
        ),
        "slo_window_minutes": float(slo.get("window_minutes", 60)),
        "availability": float(slo.get("availability", 0.99)),
        "latency_route": str(slo.get("latency_route", "/api/incidents")),
        "latency_p95_ms": float(slo.get("latency_p95_ms", 300)),
        "min_samples": int(slo.get("min_samples", 20)),
        "instance_stale_seconds": float(cfg.get("instance_stale_seconds", 15)),
    }


# ---------------------------------------------------------------- alerts

def snapshot(store, now: datetime | None = None) -> PlatformSnapshot:
    now = now or datetime.now(UTC)
    cfg = platform_settings()
    open_incidents = [i for i in store.list_incidents() if i.status is not Status.RESOLVED]
    beat = store.last_beat("worker")
    q = store.queue_stats(now)
    since = now - timedelta(seconds=cfg["thresholds"].revert_window_seconds)
    reverts = [{"event_id": e.id, "incident_id": e.entity_id, "ts": e.ts, "type": e.type, "payload": e.payload}
               for e in store.events_since(REVERT_EVENTS, since)]
    return PlatformSnapshot(
        now=now,
        open_incidents=open_incidents,
        worker_heartbeat_age=(now - beat["beat_at"]).total_seconds() if beat else None,
        oldest_job_age=q["oldest_age_seconds"],
        queue_depth=q["depth"],
        reverts=reverts,
    )


def evaluate_alerts(store, now: datetime | None = None, actor: str = "platform") -> list[dict]:
    """Evaluate the three alerts and store them. Returns [{"alert", "change"}] for state changes."""
    now = now or datetime.now(UTC)
    changes = []
    for r in evaluate(snapshot(store, now), platform_settings()["thresholds"]):
        change = store.apply_alert(name=r.rule.name, condition=r.rule.condition, window=r.rule.window,
                                   recovery=r.rule.recovery, firing=r.firing, value=r.value, evidence=r.evidence,
                                   now=now, actor=actor)
        if change:
            changes.append({"alert": r.rule.name, "change": change})
    return changes


def alerts_view(store) -> list[dict]:
    """Current state + last fire/clear time, plus each alert's own fired/cleared history (evidence)."""
    rows = store.alerts()
    for row in rows:
        row["history"] = [
            {"id": e.id, "type": e.type, "ts": e.ts, "value": e.payload.get("value")}
            for e in store.history(f"alert:{row['name']}")[-20:]
        ]
    return rows


# ---------------------------------------------------------------- own SLO and API metrics

def api_metrics(store, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    cfg = platform_settings()
    window = timedelta(minutes=cfg["slo_window_minutes"])
    samples = store.request_samples(now - window)
    route = store.request_samples(now - window, route=cfg["latency_route"], method="GET")
    last5 = store.request_samples(now - timedelta(minutes=5))
    route_ms = [ms for _, _, ms in route]
    slos = own_slos([s for _, s, _ in samples], route_ms, availability_objective=cfg["availability"],
                    latency_route=cfg["latency_route"], latency_p95_ms=cfg["latency_p95_ms"],
                    window=f"the last {cfg['slo_window_minutes']:g} min", min_samples=cfg["min_samples"])
    per_instance: dict[str, int] = {}
    for inst, _, _ in last5:
        per_instance[inst] = per_instance.get(inst, 0) + 1
    return {
        "window_minutes": cfg["slo_window_minutes"],
        "rate_per_min_5m": round(len(last5) / 5, 2),
        "rate_per_min_by_instance_5m": {k: round(v / 5, 2) for k, v in sorted(per_instance.items())},
        "errors_5xx_5m": sum(1 for _, s, _ in last5 if s >= 500),
        "p50_ms_5m": percentile([ms for _, _, ms in last5], 50),
        "p95_ms_5m": percentile([ms for _, _, ms in last5], 95),
        "own_slo": [vars(s) for s in slos],
    }


def action_counts(store, now: datetime | None = None, hours: float = 24) -> dict:
    now = now or datetime.now(UTC)
    c = store.count_events(ACTION_EVENTS, now - timedelta(hours=hours))
    return {"window_hours": hours, "succeeded": c[E.ACTION_EXECUTED] + c[E.ACTION_REPLAYED],
            "failed": c[E.ACTION_FAILED], "refused": c[E.ACTION_REFUSED], "by_type": c}


# ---------------------------------------------------------------- API instances (R17)

def api_beat(store, ready: bool, note: str) -> None:
    s = settings()
    store.beat(f"api:{s.instance}", s.instance, {"ready": ready, "db": note})


def instances(store, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(UTC)
    stale = platform_settings()["instance_stale_seconds"]
    out = []
    for b in store.beats("api:"):
        age = (now - b["beat_at"]).total_seconds()
        up = age <= stale
        out.append({"instance": b["instance"], "heartbeat_age_seconds": round(age, 1), "up": up,
                    "ready": bool(b["info"].get("ready")) and up, "db": b["info"].get("db")})
    return out


class ApiBackground:
    """One daemon thread per API instance: instance heartbeat + alert evaluation every alert_eval_seconds."""

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="platform-background", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        import time

        from sardar.app.deps import store
        from sardar.app.routers.platform import _db_check
        from sardar.app.telemetry import log

        last_eval = 0.0
        while True:
            try:
                readable, writable, note = _db_check()
                api_beat(store(), readable, note)
                if writable and time.monotonic() - last_eval >= platform_settings()["alert_eval_seconds"]:
                    last_eval = time.monotonic()
                    for c in evaluate_alerts(store(), actor=f"platform@{settings().instance}"):
                        log.info("alert %s %s", c["alert"], c["change"])
            except Exception as exc:  # the store may be down; keep trying
                log.warning("platform background tick failed: %s", exc)
            if self._stop.wait(HEARTBEAT_SECONDS):
                return
