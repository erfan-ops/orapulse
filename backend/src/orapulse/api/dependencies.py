"""FastAPI dependencies for process settings and structured logs."""

from __future__ import annotations

from collections.abc import Generator
from typing import cast

import structlog
from fastapi import HTTPException, Request, status
from sqlalchemy.orm import Session
from structlog.stdlib import BoundLogger

from orapulse.core.config import Settings
from orapulse.db.session import SessionFactory


def get_settings(request: Request) -> Settings:
    """Resolve immutable settings from this application's state."""

    return cast(Settings, request.app.state.settings)


def get_db(request: Request) -> Generator[Session, None, None]:
    """Yield one request-scoped central SQLAlchemy session."""

    factory = request.app.state.session_factory
    if factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Central application database is not configured",
        )
    with cast(SessionFactory, factory)() as session:
        yield session


def get_logger(request: Request) -> BoundLogger:
    """Create a logger bound to the validated request correlation identifier."""

    return cast(
        BoundLogger,
        structlog.get_logger().bind(request_id=request.state.request_id),
    )
