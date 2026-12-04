"""Map domain errors to HTTP (CONTRACTS.md §7). Owner: Sagor.

Body shape everywhere: {"error": "<CODE>", "message": "...", "detail": "..."}.
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from sardar.domain import errors as e

HTTP_STATUS: dict[type[e.DomainError], int] = {
    e.ValidationFailed: 422,
    e.NotFound: 404,
    e.ForbiddenRole: 403,
    e.ApprovalMissing: 409,
    e.InvalidTransition: 409,
    e.RecentHumanChange: 409,
    e.ControllerConflict: 409,
    e.VerificationMissing: 409,
    e.KillSwitchOn: 409,
    e.VersionConflict: 409,
    e.DegradedReadOnly: 503,
    e.AiUnavailable: 503,
}


def status_for(exc: e.DomainError) -> int:
    for cls in type(exc).__mro__:
        if cls in HTTP_STATUS:
            return HTTP_STATUS[cls]
    return 500


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(e.DomainError)
    async def _domain_error(_: Request, exc: e.DomainError) -> JSONResponse:
        return JSONResponse(status_code=status_for(exc), content=exc.to_body())

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields = ", ".join(".".join(str(p) for p in err.get("loc", ())) for err in exc.errors())
        body = e.ValidationFailed("Request body or parameters are invalid", detail=f"check: {fields}").to_body()
        return JSONResponse(status_code=422, content=body)
