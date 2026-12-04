"""Platform health (R17, R13, statement §14A/§14C). Owner: Sagor.

- /health: the process is alive (liveness).
- /ready: this instance can serve. 503 only when the store cannot be read and written or migrations are
  pending, because then nothing this instance answers is trustworthy. A stopped worker or an open breaker
  does NOT make the instance unready (statement §14A: "if the worker is stopped, the API stays up and the
  incident list stays readable"; both instances share the worker, so failing readiness on it would take
  the whole API down). Those show up in `degraded` instead.
- nginx (infra/nginx.conf) drops an instance that errors or returns 502/503 and retries the request on the
  other one.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from sardar.adapters.metrics.factory import COLLECTOR_DEGRADED, metrics_status
from sardar.adapters.resilience import breaker_snapshots
from sardar.adapters.store.migrate import pending
from sardar.app import platform_ops, telemetry
from sardar.app.config import settings
from sardar.app.deps import adapter_choices, fixture_reading, store, worker_settings

router = APIRouter(tags=["platform"])


@router.get("/health")
def health() -> dict:
    return {"status": "alive", "instance": settings().instance}


def _db_check() -> tuple[bool, bool, str]:
    """(readable, writable, note)."""
    s = settings()
    try:
        missing = pending(s.db_path)
        if missing:
            return False, False, f"migrations pending: {', '.join(missing)}"
        conn = sqlite3.connect(str(s.db_path), timeout=2.0)
        try:
            conn.execute("SELECT 1 FROM events LIMIT 1").fetchall()
        finally:
            conn.close()
    except Exception as exc:  # report, never crash the probe
        return False, False, f"db error: {exc}"
    if not store().healthy():
        return True, False, "read-only: the store cannot take a write lock"
    return True, True, "ok"


def _worker_and_queue(db_ok: bool) -> tuple[dict, dict]:
    """Worker heartbeat age and outbox stats; empty when the store itself is unreadable."""
    if not db_ok:
        return {"alive": False, "reason": "store unavailable"}, {}
    s = store()
    beat = s.last_beat("worker")
    stale_after = 3 * worker_settings()["heartbeat_seconds"]
    if beat is None:
        worker = {"alive": False, "reason": "no heartbeat yet (is `make worker` running?)"}
    else:
        age = (datetime.now(UTC) - beat["beat_at"]).total_seconds()
        worker = {"alive": age <= stale_after, "instance": beat["instance"], "heartbeat_age_seconds": round(age, 1),
                  "stale_after_seconds": stale_after, "topics": beat["info"].get("topics", [])}
        if not worker["alive"]:
            worker["reason"] = f"last heartbeat {round(age)} s ago"
    return worker, s.queue_stats()


def _metrics_port() -> dict | None:
    """Selected metrics port health (R7); a broken adapters.yaml must not break the probe."""
    try:
        return metrics_status()
    except Exception as exc:
        return {"state": "unknown", "reason": str(exc)}


def _degraded(writable: bool, worker: dict, breakers: list[dict], metrics: dict | None = None) -> list[str]:
    out = []
    if not writable:
        out.append("store_read_only")
    if not worker.get("alive"):
        out.append("worker")
    out += [b["name"] for b in breakers if b["state"] != "closed"]
    if metrics and metrics.get("state") not in ("ok", "unknown"):
        out.append(COLLECTOR_DEGRADED)
    return out


@router.get("/ready")
def ready() -> JSONResponse:
    readable, writable, db = _db_check()
    worker, _ = _worker_and_queue(readable)
    breakers = breaker_snapshots()
    body = {
        "ready": readable,
        "instance": settings().instance,
        "checks": {"db": db, "worker": "alive" if worker.get("alive") else worker.get("reason", "down")},
        "degraded": _degraded(writable, worker, breakers, _metrics_port()),
        "read_only": readable and not writable,
    }
    return JSONResponse(status_code=200 if readable else 503, content=body)


@router.get("/platform/status")
def platform_status() -> dict:
    readable, writable, db = _db_check()
    worker, queue = _worker_and_queue(readable)
    breakers = breaker_snapshots()
    metrics_port = _metrics_port()
    return {
        "instance": settings().instance,
        "db": db,
        "ready": readable,
        "read_only": readable and not writable,
        "degraded": _degraded(writable, worker, breakers, metrics_port),
        "metrics_port": metrics_port,
        "adapters": adapter_choices(),
        "fixture_reading": fixture_reading(),
        "worker": worker,
        "queue": queue,
        "breakers": breakers,
        **_metrics(readable),
    }


def _metrics(readable: bool) -> dict:
    """R13 / §14B numbers. Empty when the store is unreadable (the status itself must still answer)."""
    if not readable:
        return {"instances": [], "api": None, "actions": None, "alerts": [], "telemetry_dropped": telemetry.dropped()}
    s = store()
    return {
        "instances": platform_ops.instances(s),
        "api": platform_ops.api_metrics(s),
        "actions": platform_ops.action_counts(s),
        "alerts": [{k: a[k] for k in ("name", "state", "value", "last_fired_at", "last_cleared_at")}
                   for a in s.alerts()],
        "telemetry_dropped": telemetry.dropped(),
    }


@router.get("/platform/alerts")
def platform_alerts() -> list[dict]:
    """The three §14B alerts: condition, window, recovery, state, last fire/clear, evidence and history."""
    return platform_ops.alerts_view(store())


@router.get("/platform/spans")
def platform_spans(limit: int = Query(50, ge=1, le=500), prefix: str | None = None) -> list[dict]:
    """Latest finished spans of every process (stage.*, job.*, tool.*, llm.*, http ...), newest first."""
    return store().recent_spans(limit=limit, prefix=prefix)
