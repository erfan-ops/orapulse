"""Explicit UTC conversion helpers for API and plain TIMESTAMP persistence."""

from __future__ import annotations

import re
from datetime import UTC, datetime

_ISO8601_TIMESTAMP = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$"
)


def parse_iso8601_timestamp(value: object) -> datetime | None:
    """Require ISO-8601 timestamp text while allowing datetime values in Python callers."""

    if value is None or isinstance(value, datetime):
        return value
    if not isinstance(value, str) or _ISO8601_TIMESTAMP.fullmatch(value) is None:
        raise ValueError("Timestamp must use ISO-8601 with Z or a numeric UTC offset")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("Timestamp must use ISO-8601 with Z or a numeric UTC offset") from None


def utc_naive(value: datetime) -> datetime:
    """Convert an aware instant to UTC-naive; interpret a naive value as UTC."""

    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def utc_iso(value: datetime) -> str:
    """Serialize a stored UTC-naive or aware instant as an ISO-8601 UTC string."""

    instant = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return instant.isoformat(timespec="microseconds").replace("+00:00", "Z")
