"""Alembic environments use only the configured central application schema."""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool
from sqlalchemy.engine import Connection, Engine

from orapulse import models as _models  # noqa: F401
from orapulse.core.config import Settings
from orapulse.db.base import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _database_url(settings: Settings) -> str:
    if settings.database_url is None:
        raise ValueError("ORAPULSE_DATABASE_URL must be set to the central application schema")
    return settings.database_url.get_secret_value()


def _run_with_connection(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        version_table="op_alembic_version",
        compare_type=True,
        compare_server_default=True,
        render_as_batch=False,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_offline() -> None:
    """Generate SQL without connecting to or modifying an Oracle database."""

    context.configure(
        url=_database_url(Settings()),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        version_table="op_alembic_version",
        compare_type=True,
        compare_server_default=True,
        render_as_batch=False,
        output_buffer=config.output_buffer,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Connect as the externalized application-schema identity, never as SYS."""

    injected_connection = config.attributes.get("connection")
    if isinstance(injected_connection, Connection):
        _run_with_connection(injected_connection)
        return

    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = _database_url(Settings())
    connectable: Engine = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        pool_pre_ping=True,
    )
    try:
        with connectable.connect() as connection:
            _run_with_connection(connection)
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
