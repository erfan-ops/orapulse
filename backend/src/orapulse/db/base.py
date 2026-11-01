"""Shared SQLAlchemy declarative metadata for Alembic migrations."""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base for OraPulse-owned central-schema entities."""
