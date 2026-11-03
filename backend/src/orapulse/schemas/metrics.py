"""Typed, validated time-series history contracts."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from orapulse.core.time import parse_iso8601_timestamp, utc_iso, utc_naive
from orapulse.oracle.metrics import METRIC_CATALOG

METRIC_DEFINITIONS = {definition.key: definition for definition in METRIC_CATALOG}
MAX_HISTORY_WINDOW_DAYS = 30
MAX_HISTORY_METRICS = 24
MAX_HISTORY_PAGE_SIZE = 2_000
MAX_HISTORY_POINTS_PER_SERIES = 2_000


class MetricHistoryQuery(BaseModel):
    """Normalize and constrain user-supplied metric keys and timestamps."""

    model_config = ConfigDict(extra="forbid")

    keys: list[str] = Field(min_length=1, max_length=MAX_HISTORY_METRICS)
    start: datetime = Field(alias="from")
    end: datetime = Field(alias="to")
    interval_seconds: int = Field(default=0, ge=0, le=86_400, alias="interval")
    limit: int = Field(default=2_000, ge=1, le=MAX_HISTORY_PAGE_SIZE)
    before: datetime | None = None
    before_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")

    @field_validator("keys")
    @classmethod
    def validate_metric_keys(cls, keys: list[str]) -> list[str]:
        if any(key not in METRIC_DEFINITIONS for key in keys):
            raise ValueError("One or more metric keys are not supported")
        if len(keys) != len(set(keys)):
            raise ValueError("Metric keys must not be repeated")
        return keys

    @field_validator("start", "end", "before", mode="before")
    @classmethod
    def normalize_timestamps(cls, value: object) -> datetime | None:
        timestamp = parse_iso8601_timestamp(value)
        if timestamp is None:
            return None
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("Timestamps must include Z or a numeric UTC offset")
        try:
            return utc_naive(timestamp)
        except (OverflowError, ValueError):
            raise ValueError("Timestamp is outside the supported UTC range") from None

    @model_validator(mode="after")
    def validate_window(self) -> MetricHistoryQuery:
        if self.end <= self.start:
            raise ValueError("History end must be after start")
        if (self.end - self.start).total_seconds() > MAX_HISTORY_WINDOW_DAYS * 86_400:
            raise ValueError("History window exceeds the 30-day maximum")
        if self.before is not None and not self.start <= self.before <= self.end:
            raise ValueError("History cursor must be within the requested time window")
        if (self.before is None) != (self.before_id is None):
            raise ValueError("History cursor timestamp and sample ID must be provided together")
        if self.interval_seconds > 0 and self.before is not None:
            raise ValueError("Interval downsampling cannot be combined with cursor pagination")
        return self


class MetricHistoryPoint(BaseModel):
    """One observed metric sample; null values preserve invalid/baseline samples."""

    model_config = ConfigDict(extra="forbid")

    sampled_at: str
    value: Decimal | None
    raw_value: Decimal | None
    unit: str
    raw_unit: str
    kind: Literal["gauge", "counter"]
    quality: str
    dimension: str | None


class MetricHistorySeries(BaseModel):
    """A requested metric with stable unit and dimension series."""

    model_config = ConfigDict(extra="forbid")

    key: str
    dimension: str | None
    unit: str
    kind: Literal["gauge", "counter"]
    expected_interval_seconds: int
    points: list[MetricHistoryPoint]


class MetricHistoryResponse(BaseModel):
    """Bounded metrics payload with explicit pagination and coverage metadata."""

    model_config = ConfigDict(extra="forbid")

    database_id: str
    start: str
    end: str
    interval_seconds: int
    max_points_per_series: int
    next_before: str | None
    next_before_id: str | None
    has_more: bool
    series: list[MetricHistorySeries]


class MetricHistoryCleanupResponse(BaseModel):
    """Counts removed by one explicitly requested, bounded retention pass."""

    model_config = ConfigDict(extra="forbid")

    retention_days: int = Field(ge=7, le=3650)
    deleted_metric_samples: int = Field(ge=0)
    deleted_session_samples: int = Field(ge=0)
    deleted_tablespace_samples: int = Field(ge=0)
    deleted_top_sql_samples: int = Field(ge=0)
    deleted_collection_runs: int = Field(ge=0)


__all__ = [
    "MAX_HISTORY_METRICS",
    "MAX_HISTORY_PAGE_SIZE",
    "MAX_HISTORY_POINTS_PER_SERIES",
    "MAX_HISTORY_WINDOW_DAYS",
    "METRIC_DEFINITIONS",
    "MetricHistoryCleanupResponse",
    "MetricHistoryPoint",
    "MetricHistoryQuery",
    "MetricHistoryResponse",
    "MetricHistorySeries",
    "utc_iso",
]
