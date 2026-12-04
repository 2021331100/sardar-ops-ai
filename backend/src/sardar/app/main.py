"""FastAPI application. Owner: Sagor.

Run two instances (R17): `make api` starts 8001 and 8002 behind nginx (`make lb`, port 8080).
Every route lives under /api (CONTRACTS.md §9).
"""

from __future__ import annotations

from fastapi import FastAPI

from sardar.app.errors import install_error_handlers
from sardar.app.routers import (
    actions,
    agent,
    approvals,
    attribution,
    controls,
    evidence,
    incidents,
    learn,
    observations,
    plans,
    platform,
    revisions,
    scenarios,
    slo,
    verification,
)

ROUTERS = (
    platform, incidents,                                         # Sagor
    slo, observations, scenarios,                                # Milon
    attribution, agent, learn, revisions, evidence,              # Omi
    plans, approvals, actions, verification, controls,           # Ebratul
)


def create_app() -> FastAPI:
    app = FastAPI(title="SARDAR OPS AI", version="0.1.0", openapi_url="/api/openapi.json", docs_url="/api/docs")
    install_error_handlers(app)
    for module in ROUTERS:
        app.include_router(module.router, prefix="/api")
    return app


app = create_app()
