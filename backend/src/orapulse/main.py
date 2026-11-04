"""FastAPI application factory with separate collector process lifecycle."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from uuid import UUID, uuid4

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import Response

from orapulse.api.alerts import router as alerts_router
from orapulse.api.auth import _dummy_password_hash
from orapulse.api.auth import router as auth_router
from orapulse.api.diagnostics import router as diagnostics_router
from orapulse.api.health import router as health_router
from orapulse.api.metrics import router as metrics_router
from orapulse.api.overview import router as overview_router
from orapulse.api.targets import router as targets_router
from orapulse.core.config import Settings, get_settings
from orapulse.core.logging import configure_logging
from orapulse.db.session import create_central_engine, create_session_factory
from orapulse.oracle.connections import TargetConnectionManager

log = structlog.get_logger(__name__)


def _request_id(incoming: str | None) -> str:
    """Accept only a UUID request ID; replace arbitrary client input."""

    if incoming is not None:
        try:
            return str(UUID(incoming))
        except ValueError:
            pass
    return str(uuid4())


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build an isolated API application; database engines are app-scoped."""

    app_settings = settings if settings is not None else get_settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncGenerator[None, None]:
        configure_logging(app_settings.log_level)
        engine = (
            create_central_engine(app_settings) if app_settings.database_url is not None else None
        )
        application.state.engine = engine
        application.state.session_factory = (
            create_session_factory(engine) if engine is not None else None
        )
        application.state.target_manager = TargetConnectionManager(app_settings)
        try:
            if engine is not None:
                from sqlalchemy.orm import Session

                from orapulse.api.auth import bootstrap_admin

                with Session(engine) as session:
                    try:
                        bootstrap_admin(session, app_settings)
                        session.commit()
                    except Exception:
                        session.rollback()
                        raise
            yield
        finally:
            target_manager = application.state.target_manager
            if target_manager is not None:
                target_manager.close()
            if engine is not None:
                engine.dispose()

    application = FastAPI(
        title="OraPulse API",
        summary="API and operational health endpoints for OraPulse.",
        version="0.1.0",
        docs_url="/docs" if app_settings.environment != "production" else None,
        redoc_url="/redoc" if app_settings.environment != "production" else None,
        openapi_url="/openapi.json" if app_settings.environment != "production" else None,
        lifespan=lifespan,
    )
    application.state.settings = app_settings
    application.state.engine = None
    application.state.session_factory = None
    application.state.logger = log
    application.state.dummy_password_hash = _dummy_password_hash()

    application.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-Request-ID", "X-CSRF-Token"],
        expose_headers=["X-Request-ID"],
    )

    @application.middleware("http")
    async def attach_request_id(request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = _request_id(request.headers.get("x-request-id"))
        request.state.request_id = request_id
        with structlog.contextvars.bound_contextvars(request_id=request_id):
            response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response

    @application.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, error: RequestValidationError
    ) -> JSONResponse:
        """Return safe field diagnostics without echoing secret-bearing input values."""

        request_id = getattr(request.state, "request_id", "unavailable")
        secret_fields = {"password", "token", "secret", "credential", "key"}
        issues = [
            {
                "loc": issue.get("loc", ()),
                "msg": (
                    "Invalid value"
                    if any(
                        isinstance(part, str)
                        and any(field in part.casefold() for field in secret_fields)
                        for part in issue.get("loc", ())
                    )
                    else issue.get("msg", "Invalid value")
                ),
                "type": issue.get("type", "value_error"),
            }
            for issue in error.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={"detail": issues, "request_id": request_id},
            headers={"X-Request-ID": request_id},
        )

    @application.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, error: Exception) -> JSONResponse:
        request_id = getattr(request.state, "request_id", "unavailable")
        log.error(
            "Unhandled application error",
            error_type=type(error).__name__,
            request_id=request_id,
        )
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error", "request_id": request_id},
            headers={"X-Request-ID": request_id},
        )

    application.include_router(health_router)
    application.include_router(auth_router)
    application.include_router(targets_router)
    application.include_router(metrics_router)
    application.include_router(overview_router)
    application.include_router(alerts_router)
    application.include_router(diagnostics_router)
    return application


app = create_app()
