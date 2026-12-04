"""FastAPI application. Owner: Sagor.

Run two instances (R17): `make api` starts 8001 and 8002 behind nginx (`make lb`, port 8080).
Every route lives under /api (CONTRACTS.md §9).

Each request runs inside an `http <METHOD> <route>` span and is recorded (route template, status, handler
time) for the platform's own request rate, availability and p95 (R13). The lifespan starts telemetry and
the instance background thread (heartbeat + alert evaluation, app/platform_ops.py).
"""

from __future__ import annotations

import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request

from sardar.app import telemetry
from sardar.app.config import settings
from sardar.app.errors import install_error_handlers
from sardar.app.platform_ops import ApiBackground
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


def _route_template(request: Request) -> str:
    """The route template (/api/incidents/{incident_id}), not the raw path, so metrics stay low-cardinality.

    FastAPI keeps an included router's own path in scope["route"] (without the "/api" prefix), so the prefix
    is taken back from the request path: same number of trailing segments as the template.
    """
    route = request.scope.get("route")
    template = getattr(route, "path", None)
    if not template:
        return "unmatched"
    path_parts = request.url.path.rstrip("/").split("/")
    tmpl_parts = template.rstrip("/").split("/")
    if template.startswith("/api") or len(path_parts) < len(tmpl_parts):
        return template
    prefix = "/".join(path_parts[: len(path_parts) - len(tmpl_parts) + 1])
    return prefix + template if prefix else template


def create_app(background: bool = True) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI):
        telemetry.setup(settings().instance)
        worker = ApiBackground()
        if background:
            worker.start()
        yield
        worker.stop()
        telemetry.flush()

    app = FastAPI(title="SARDAR OPS AI", version="0.1.0", openapi_url="/api/openapi.json", docs_url="/api/docs",
                  lifespan=lifespan)
    install_error_handlers(app)

    @app.middleware("http")
    async def observe(request: Request, call_next):
        start = time.perf_counter()
        status = 500
        with telemetry.span(f"http {request.method}", **{"http.request.method": request.method,
                                                          "url.path": request.url.path}) as s:
            try:
                response = await call_next(request)
                status = response.status_code
                return response
            finally:
                route = _route_template(request)
                s.update_name(f"http {request.method} {route}")
                s.set_attribute("http.route", route)
                s.set_attribute("http.response.status_code", status)
                if route.startswith("/api"):
                    telemetry.record_request(request.method, route, status, (time.perf_counter() - start) * 1000,
                                             settings().instance)

    for module in ROUTERS:
        app.include_router(module.router, prefix="/api")
    return app


app = create_app()
