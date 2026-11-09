"""Central application-schema engine creation and injected session dependencies."""

from __future__ import annotations

from collections.abc import Generator
from typing import cast

from fastapi import HTTPException, Request, status
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from orapulse.core.config import Settings

SessionFactory = sessionmaker[Session]


def create_session_factory(engine: Engine) -> SessionFactory:
    """Create one reusable sync session factory for a process-scoped engine."""

    return sessionmaker(bind=engine, expire_on_commit=False, class_=Session)


def get_optional_engine(request: Request) -> Engine | None:
    """Resolve a configured central engine when a route must report its absence."""

    engine = request.app.state.engine
    return cast(Engine | None, engine)


def create_central_engine(settings: Settings) -> Engine:
    """Create a bounded Oracle engine for the application schema, never a target."""

    if settings.database_url is None:
        raise ValueError("Central Oracle database URL is not configured")

    return create_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        pool_size=12,
        max_overflow=0,
        pool_timeout=15,
        pool_recycle=1800,
    )


def get_engine(request: Request) -> Engine:
    """Inject the app-scoped central Oracle engine into synchronous route handlers."""

    engine = request.app.state.engine
    if engine is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Central application database is not configured",
        )
    return cast(Engine, engine)


def get_db(request: Request) -> Generator[Session, None, None]:
    """Yield and close a synchronous SQLAlchemy session from app-scoped state."""

    factory = request.app.state.session_factory
    if factory is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Central application database is not configured",
        )

    with cast(SessionFactory, factory)() as session:
        yield session
