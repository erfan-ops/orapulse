"""Explicit UTC conversion helpers for API and plain TIMESTAMP persistence."""

from __future__ import annotations

from datetime import UTC, datetime


def utc_naive(value: datetime) -> datetime:
    """Convert an aware instant to UTC-naive; interpret a naive value as UTC."""

    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def utc_iso(value: datetime) -> str:
    """Serialize a stored UTC-naive or aware instant as an ISO-8601 UTC string."""

    instant = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return instant.isoformat(timespec="microseconds").replace("+00:00", "Z")
