"""FastAPI application factory.

Run locally with::

    uvicorn app.main:app --app-dir backend --reload
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app import __version__
from app.api.routes import analysis, health, review
from app.core.config import Settings, get_settings
from app.core.exceptions import TestPilotError
from app.core.logging import configure_logging, get_logger
from app.schemas.common import ErrorDetail, ErrorResponse

logger = get_logger(__name__)


def _error(status_code: int, code: str, message: str) -> JSONResponse:
    body = ErrorResponse(error=ErrorDetail(code=code, message=message))
    return JSONResponse(status_code=status_code, content=body.model_dump())


def _register_exception_handlers(application: FastAPI) -> None:
    @application.exception_handler(TestPilotError)
    async def _handle_domain_error(_: Request, exc: TestPilotError) -> JSONResponse:
        return _error(exc.status_code, exc.error_code, exc.message)

    @application.exception_handler(RequestValidationError)
    async def _handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        parts = []
        for err in exc.errors():
            location = ".".join(str(p) for p in err.get("loc", ()) if p != "body")
            parts.append(f"{location}: {err.get('msg')}" if location else str(err.get("msg")))
        return _error(422, "validation_error", "; ".join(parts))

    @application.exception_handler(Exception)
    async def _handle_unexpected(_: Request, exc: Exception) -> JSONResponse:
        # Log full details server-side; never leak internals to the client.
        logger.exception("Unhandled error: %s", type(exc).__name__)
        return _error(500, "internal_error", "An unexpected error occurred.")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    application = FastAPI(
        title=settings.app_name,
        version=__version__,
        description=(
            "AI-powered software testing and code quality analysis. "
            "Submitted code is analysed statically and is never executed on the host."
        ),
    )
    _register_exception_handlers(application)
    application.include_router(health.router, prefix=settings.api_prefix)
    application.include_router(analysis.router, prefix=settings.api_prefix)
    application.include_router(review.router, prefix=settings.api_prefix)
    return application


app = create_app()
