"""Bounded persisted diagnostic and storage response contracts."""

from __future__ import annotations

import base64
import binascii
import json
from datetime import datetime
from typing import Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from orapulse.core.time import parse_iso8601_timestamp, utc_iso, utc_naive

MAX_DIAGNOSTIC_ROWS = 200
MAX_TABLESPACE_HISTORY_POINTS = 2_000
MAX_TABLESPACE_HISTORY_DAYS = 30
MAX_SORT_TOKEN_LENGTH = 512
TopSqlSort = Literal["elapsed_time_us", "cpu_time_us", "buffer_gets", "executions"]
_TOP_SQL_SORTS = frozenset(get_args(TopSqlSort))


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


class SessionBlockingPair(BaseModel):
    """One persisted waiter/blocker relationship within the same bounded snapshot."""

    model_config = ConfigDict(extra="forbid")

    waiter_sid: int
    waiter_username: str | None
    waiter_sql_id: str | None
    waiter_seconds_in_wait: int | None
    blocker_sid: int
    blocker_username: str | None
    blocker_status: str | None
    blocker_program: str | None
    blocker_in_sample: bool
    root_blocker_sid: int


class SessionSnapshotResponse(BaseModel):
    """One page of the most recent persisted session snapshot."""

    model_config = ConfigDict(extra="forbid")

    database_id: str
    sampled_at: str | None
    run_id: str | None
    snapshot_count: int | None = None
    expected_interval_seconds: int
    rows: list[SessionDiagnostic]
    blocking_pairs: list[SessionBlockingPair] = []
    capability_status: str | None = None
    capability_error: str | None = None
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


def encode_top_sql_sort_token(
    *,
    sort_by: TopSqlSort,
    sampled_at: datetime,
    run_id: str,
    snapshot_count: int,
) -> str:
    """Encode the snapshot identity and ranking field so continuation cannot reorder."""

    payload = {
        "v": 1,
        "sort_by": sort_by,
        "sampled_at": utc_iso(sampled_at),
        "run_id": run_id,
        "snapshot_count": snapshot_count,
    }
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_top_sql_sort_token(token: str) -> dict[str, Any]:
    padded = token + "=" * (-len(token) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except (binascii.Error, UnicodeError, ValueError):
        raise ValueError("Top-SQL sort token is malformed") from None
    if not isinstance(payload, dict) or payload.get("v") != 1:
        raise ValueError("Top-SQL sort token is malformed")
    if payload.get("sort_by") not in _TOP_SQL_SORTS:
        raise ValueError("Top-SQL sort token is malformed")
    if not isinstance(payload.get("sampled_at"), str):
        raise ValueError("Top-SQL sort token is malformed")
    if not isinstance(payload.get("run_id"), str):
        raise ValueError("Top-SQL sort token is malformed")
    if not isinstance(payload.get("snapshot_count"), int) or isinstance(
        payload.get("snapshot_count"), bool
    ):
        raise ValueError("Top-SQL sort token is malformed")
    return payload


class TopSqlSnapshotQuery(DiagnosticSnapshotQuery):
    """Snapshot paging controls plus an allowlisted, continuation-bound SQL ranking field."""

    sort_by: TopSqlSort = "elapsed_time_us"
    sort_token: str | None = Field(default=None, min_length=8, max_length=MAX_SORT_TOKEN_LENGTH)

    @model_validator(mode="after")
    def validate_sort_binding(self) -> TopSqlSnapshotQuery:
        if self.offset == 0:
            if self.sort_token is not None:
                raise ValueError("Initial Top-SQL page must not include a sort token")
            return self
        if self.sort_token is None:
            raise ValueError("Top-SQL continuation requires the sort token from the previous page")
        if self.sampled_at is None:
            raise ValueError("Top-SQL continuation requires its original snapshot timestamp")
        payload = _decode_top_sql_sort_token(self.sort_token)
        if (
            payload["sampled_at"] != utc_iso(self.sampled_at)
            or payload["run_id"] != self.run_id
            or payload["snapshot_count"] != self.snapshot_count
        ):
            raise ValueError("Top-SQL sort token does not match the continuation cursor")
        if "sort_by" in self.model_fields_set and self.sort_by != payload["sort_by"]:
            raise ValueError("Top-SQL continuation must preserve the original sort field")
        self.sort_by = payload["sort_by"]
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
    """One bounded shared-pool SQL counter row; SQL text is optional and bounded."""

    model_config = ConfigDict(extra="forbid")

    sql_id: str
    plan_hash_value: str | None
    elapsed_time_us: str | None
    cpu_time_us: str | None
    buffer_gets: str | None
    executions: str | None
    sql_text: str | None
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
    capability_status: str | None = None
    capability_error: str | None = None
    rows: list[TopSqlObservation]
    offset: int
    next_offset: int | None
    next_sort_token: str | None = None
    has_more: bool
    row_count: int


__all__ = [
    "DiagnosticSnapshotQuery",
    "MAX_DIAGNOSTIC_ROWS",
    "MAX_SORT_TOKEN_LENGTH",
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
    "encode_top_sql_sort_token",
]
