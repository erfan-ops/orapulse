"""Bounded persisted diagnostic and storage response contracts."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from orapulse.core.time import parse_iso8601_timestamp, utc_naive

MAX_DIAGNOSTIC_ROWS = 200
MAX_TABLESPACE_HISTORY_POINTS = 2_000
MAX_TABLESPACE_HISTORY_DAYS = 30
TopSqlSort = Literal["elapsed_time_us", "cpu_time_us", "buffer_gets", "executions"]


class SessionDiagnostic(BaseModel):
    """One persisted, bounded session observation without SQL text or binds."""

    model_config = ConfigDict(extra="forbid")

    sid: int
    username: str | None
    status: str | None
    program: str | None
    machine: str | None
    sql_id: str | None
    event: str | None
    wait_class: str | None
    blocking_session: int | None
    seconds_in_wait: int | None
    sampled_at: str


class SessionSnapshotResponse(BaseModel):
    """One page of the most recent persisted session snapshot."""

    model_config = ConfigDict(extra="forbid")

    database_id: str
    sampled_at: str | None
    run_id: str | None
    snapshot_count: int | None = None
    rows: list[SessionDiagnostic]
    offset: int
    next_offset: int | None
    has_more: bool
    row_count: int


class TablespaceObservation(BaseModel):
    """One persisted tablespace capacity sample."""

    model_config = ConfigDict(extra="forbid")

    tablespace_name: str
    used_bytes: str
    capacity_bytes: str
    temp_used_bytes: str | None
    used_percent: float | None
    sampled_at: str


class TablespaceSnapshotResponse(BaseModel):
    """One page of the latest persisted tablespace observations."""

    model_config = ConfigDict(extra="forbid")

    database_id: str
    sampled_at: str | None
    run_id: str | None
    snapshot_count: int | None = None
    tablespaces: list[TablespaceObservation]
    offset: int
    next_offset: int | None
    has_more: bool
    row_count: int


class TablespaceHistoryQuery(BaseModel):
    """Validate a bounded timestamp window and cursor for one tablespace."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    tablespace_name: str = Field(min_length=1, max_length=128)
    start: datetime = Field(
        alias="from", description="Inclusive ISO-8601 timestamp with UTC offset."
    )
    end: datetime = Field(alias="to", description="Inclusive ISO-8601 timestamp with UTC offset.")
    limit: int = Field(default=500, ge=1, le=MAX_TABLESPACE_HISTORY_POINTS)
    after: datetime | None = Field(
        default=None,
        description="Timestamp of the final point returned by the preceding page.",
    )
    after_id: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{32}$",
        description="Sample ID paired with after to make continuation stable for tied timestamps.",
    )

    @field_validator("tablespace_name")
    @classmethod
    def normalize_tablespace_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Tablespace name must not be blank")
        return normalized

    @field_validator("start", "end", "after", mode="before")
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
    def validate_window(self) -> TablespaceHistoryQuery:
        if self.end <= self.start:
            raise ValueError("History end must be after start")
        if (self.end - self.start).total_seconds() > MAX_TABLESPACE_HISTORY_DAYS * 86_400:
            raise ValueError("Tablespace history window exceeds the 30-day maximum")
        if self.after is not None and not self.start <= self.after <= self.end:
            raise ValueError("History cursor must be within the requested time window")
        if (self.after is None) != (self.after_id is None):
            raise ValueError("History cursor timestamp and sample ID must be provided together")
        return self


class DiagnosticSnapshotQuery(BaseModel):
    """Validate the opaque cursor identifying one immutable collection run."""

    model_config = ConfigDict(extra="forbid")

    sampled_at: datetime | None = Field(
        default=None,
        description=(
            "UTC timestamp returned by the first page; required with run_id on continuation."
        ),
    )
    run_id: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{32}$",
        description=(
            "Opaque run ID returned by the first page; required with sampled_at on continuation."
        ),
    )
    snapshot_count: int | None = Field(
        default=None,
        ge=1,
        description="Original row count returned by the first page; detects partial retention.",
    )
    limit: int = Field(default=MAX_DIAGNOSTIC_ROWS, ge=1, le=MAX_DIAGNOSTIC_ROWS)
    offset: int = Field(default=0, ge=0, le=10_000)

    @field_validator("sampled_at", mode="before")
    @classmethod
    def normalize_sampled_at(cls, value: object) -> datetime | None:
        timestamp = parse_iso8601_timestamp(value)
        if timestamp is None:
            return None
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("Snapshot timestamp must include Z or a numeric UTC offset")
        try:
            return utc_naive(timestamp)
        except (OverflowError, ValueError):
            raise ValueError("Timestamp is outside the supported UTC range") from None

    @model_validator(mode="after")
    def validate_cursor(self) -> DiagnosticSnapshotQuery:
        if (self.sampled_at is None) != (self.run_id is None):
            raise ValueError("Snapshot continuation requires both sampled_at and run_id")
        if self.offset > 0 and (self.run_id is None or self.snapshot_count is None):
            raise ValueError(
                "Snapshot continuation requires sampled_at, run_id, and snapshot_count"
            )
        if self.offset == 0 and (self.run_id is not None or self.snapshot_count is not None):
            raise ValueError("Initial snapshot page must not include a continuation cursor")
        return self


class TopSqlSnapshotQuery(DiagnosticSnapshotQuery):
    """Snapshot paging controls plus an allowlisted SQL ranking field."""

    sort_by: TopSqlSort = "elapsed_time_us"

    @model_validator(mode="after")
    def require_stable_sort(self) -> TopSqlSnapshotQuery:
        if self.offset > 0 and "sort_by" not in self.model_fields_set:
            raise ValueError("Top-SQL continuation requires its original sort_by value")
        return self


class TablespaceHistoryResponse(BaseModel):
    """One bounded page of persisted tablespace trend points."""

    model_config = ConfigDict(extra="forbid")

    database_id: str
    tablespace_name: str
    start: str
    end: str
    points: list[TablespaceObservation]
    next_after: str | None
    next_after_id: str | None
    row_count: int
    has_more: bool


class TopSqlObservation(BaseModel):
    """One bounded shared-pool SQL counter row; SQL text is never returned."""

    model_config = ConfigDict(extra="forbid")

    sql_id: str
    elapsed_time_us: str | None
    cpu_time_us: str | None
    buffer_gets: str | None
    executions: str | None
    sampled_at: str


class TopSqlSnapshotResponse(BaseModel):
    """One page of a persisted SQL ID sample ranked by the selected counter."""

    model_config = ConfigDict(extra="forbid")

    database_id: str
    sampled_at: str | None
    run_id: str | None
    snapshot_count: int | None = None
    sort_by: TopSqlSort
    ranking_note: str
    rows: list[TopSqlObservation]
    offset: int
    next_offset: int | None
    has_more: bool
    row_count: int


__all__ = [
    "DiagnosticSnapshotQuery",
    "MAX_DIAGNOSTIC_ROWS",
    "MAX_TABLESPACE_HISTORY_DAYS",
    "MAX_TABLESPACE_HISTORY_POINTS",
    "SessionDiagnostic",
    "SessionSnapshotResponse",
    "TablespaceHistoryQuery",
    "TablespaceHistoryResponse",
    "TablespaceObservation",
    "TablespaceSnapshotResponse",
    "TopSqlSnapshotQuery",
    "TopSqlObservation",
    "TopSqlSnapshotResponse",
    "TopSqlSort",
]
