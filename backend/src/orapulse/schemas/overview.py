"""Secret-safe fleet overview response contracts."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class OverviewMetric(BaseModel):
    """One latest persisted scalar observation with its source time and quality."""

    model_config = ConfigDict(extra="forbid")

    key: str
    value: str | None
    unit: str
    sampled_at: str
    quality: str


OverviewTargetStatus = Literal[
    "healthy",
    "degraded",
    "unreachable",
    "no_recent_success",
    "stale",
    "unavailable",
]
OverviewRunStatus = Literal["success", "partial", "failed"]


class OverviewCollectionGroup(BaseModel):
    """One group's latest persisted run and schedule-aware freshness state."""

    model_config = ConfigDict(extra="forbid")

    group: str
    status: OverviewTargetStatus
    latest_run_status: OverviewRunStatus | None
    latest_run_error_category: str | None
    latest_run_at: str | None
    interval_seconds: int | None
    last_success_at: str | None
    next_attempt_at: str | None
    consecutive_failures: int


class OverviewTarget(BaseModel):
    """Safe registered-target card with group-level collection freshness."""

    model_config = ConfigDict(extra="forbid")

    id: str
    display_name: str
    enabled: bool
    status: OverviewTargetStatus
    collection_groups: list[OverviewCollectionGroup]
    database_name: str | None
    database_role: str | None
    open_mode: str | None
    oracle_version: str | None
    instance_name: str | None
    last_identity_at: str | None
    last_sample_at: str | None
    last_success_at: str | None
    metrics: list[OverviewMetric]


class OverviewCollectionFailure(BaseModel):
    """One safe category-only collection failure; no driver diagnostics."""

    model_config = ConfigDict(extra="forbid")

    database_id: str
    display_name: str
    group: str
    failed_at: str
    error_category: str | None


class OverviewResponse(BaseModel):
    """Bounded administrator fleet snapshot based on central-store observations.

    Status counts describe only the enabled targets included in this response, which is
    bounded to the collector cohort size. ``registered_targets`` counts every registry row,
    including disabled targets that are never collected or included.
    """

    model_config = ConfigDict(extra="forbid")

    generated_at: str
    registered_targets: int
    enabled_targets: int
    included_targets: int
    has_more_targets: bool
    healthy: int
    degraded: int
    unreachable: int
    no_recent_success: int
    stale: int
    unavailable: int
    targets: list[OverviewTarget]
    recent_failures: list[OverviewCollectionFailure]
    has_more_failures: bool
