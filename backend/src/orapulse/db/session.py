"""Central application-schema engine creation and injected session dependencies."""

from __future__ import annotations

from typing import cast

import oracledb
from fastapi import Request
from sqlalchemy import Engine, create_engine, event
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
    """Create a bounded, timed Oracle engine for the application schema, never a target."""

    if settings.database_url is None:
        raise ValueError("Central Oracle database URL is not configured")

    pool_size = max(12, settings.collector_concurrency)
    engine = create_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        pool_size=pool_size,
        max_overflow=4,
        pool_timeout=15,
        pool_recycle=1800,
        connect_args={
            "tcp_connect_timeout": settings.database_connect_timeout_seconds,
        },
    )

    @event.listens_for(engine, "connect")
    def set_driver_call_timeout(
        dbapi_connection: oracledb.Connection,
        connection_record: object,
    ) -> None:
        del connection_record
        if isinstance(dbapi_connection, oracledb.Connection):
            dbapi_connection.call_timeout = settings.database_call_timeout_ms

    return engine
