"""Counter snapshots, validity checks, rate derivation, and reset-aware baselines."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation


@dataclass(frozen=True, slots=True)
class CounterSnapshot:
    """A prior raw counter value and its UTC-naive collection instant."""

    raw_value: Decimal
    sampled_at: datetime
    instance_fingerprint: str | None


@dataclass(frozen=True, slots=True)
class CounterDelta:
    """Derived per-second rate, raw delta, and next valid baseline."""

    rate: Decimal | None
    quality: str
    next_baseline: CounterSnapshot | None
    raw_delta: Decimal | None = None


def _naive_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def derive_counter_rate(
    current_raw: Decimal | int | float | str | None,
    current_at: datetime,
    instance_fingerprint: str | None,
    previous: CounterSnapshot | None,
) -> CounterDelta:
    """Derive per-second rate, rejecting resets, identity changes and invalid intervals."""

    try:
        current = Decimal(str(current_raw)) if current_raw is not None else None
    except (InvalidOperation, ValueError, TypeError):
        current = None
    if current is None or not current.is_finite() or current < 0:
        return CounterDelta(None, "unavailable", previous)
    if instance_fingerprint is None:
        return CounterDelta(None, "instance_unavailable", previous)

    normalized_at = _naive_utc(current_at)
    next_baseline = CounterSnapshot(current, normalized_at, instance_fingerprint)
    if previous is None or previous.instance_fingerprint is None:
        return CounterDelta(None, "baseline", next_baseline)

    previous_at = _naive_utc(previous.sampled_at)
    if previous.instance_fingerprint != instance_fingerprint:
        return CounterDelta(None, "instance_changed", next_baseline)
    if current < previous.raw_value:
        return CounterDelta(None, "counter_reset", next_baseline)

    elapsed_seconds = Decimal(str((normalized_at - previous_at).total_seconds()))
    if elapsed_seconds <= 0:
        return CounterDelta(None, "invalid_interval", previous)
    raw_delta = current - previous.raw_value
    return CounterDelta(raw_delta / elapsed_seconds, "valid", next_baseline, raw_delta)
