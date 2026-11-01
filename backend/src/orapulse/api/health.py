"""Liveness and central-schema readiness endpoints."""

from __future__ import annotations

from typing import Annotated, Literal

import structlog
from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError

from orapulse.api.dependencies import get_logger
from orapulse.db.session import get_optional_engine

router = APIRouter(prefix="/health", tags=["health"])


class HealthResponse(BaseModel):
    """Safe health-state response with no driver error or connection details."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok", "ready", "not_ready"]
    checks: dict[str, Literal["ok", "not_configured", "unavailable"]] | None = None


@router.get("/live", response_model=HealthResponse)
def liveness() -> HealthResponse:
    """Report that the API process is running without performing external I/O."""

    return HealthResponse(status="ok")


@router.get("/ready", response_model=HealthResponse)
def readiness(
    response: Response,
    engine: Annotated[Engine | None, Depends(get_optional_engine)],
    logger: Annotated[structlog.stdlib.BoundLogger, Depends(get_logger)],
) -> HealthResponse:
    """Check central schema connectivity without leaking Oracle diagnostics."""

    if engine is None:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HealthResponse(status="not_ready", checks={"central_database": "not_configured"})

    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1 FROM dual"))
    except SQLAlchemyError as error:
        logger.warning("Readiness check failed", error_type=type(error).__name__)
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HealthResponse(status="not_ready", checks={"central_database": "unavailable"})

    return HealthResponse(status="ready", checks={"central_database": "ok"})
