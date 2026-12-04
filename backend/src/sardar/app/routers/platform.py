"""Platform health (R17, R13). Owner: Sagor.

/health = process alive. /ready = dependencies usable (DB read/write, migrations applied; worker heartbeat
and breaker states are added in step 4). nginx uses /api/ready to route around an unhealthy instance.
"""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from sardar.adapters.store.migrate import pending
from sardar.app.config import settings
from sardar.app.deps import adapter_choices, fixture_reading

router = APIRouter(tags=["platform"])


@router.get("/health")
def health() -> dict:
    return {"status": "alive", "instance": settings().instance}


def _db_check() -> tuple[bool, str]:
    s = settings()
    try:
        missing = pending(s.db_path)
        if missing:
            return False, f"migrations pending: {', '.join(missing)}"
        conn = sqlite3.connect(str(s.db_path), timeout=2.0)
        try:
            conn.execute("SELECT 1 FROM events LIMIT 1").fetchall()
        finally:
            conn.close()
        return True, "ok"
    except Exception as exc:  # report, never crash the probe
        return False, f"db error: {exc}"


@router.get("/ready")
def ready() -> JSONResponse:
    ok, db = _db_check()
    body = {"ready": ok, "instance": settings().instance, "checks": {"db": db}, "degraded": []}
    return JSONResponse(status_code=200 if ok else 503, content=body)


@router.get("/platform/status")
def platform_status() -> dict:
    ok, db = _db_check()
    return {
        "instance": settings().instance,
        "db": db,
        "ready": ok,
        "adapters": adapter_choices(),
        "fixture_reading": fixture_reading(),
    }
