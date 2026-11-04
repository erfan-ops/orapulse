"""Cadence-derived freshness thresholds shared by overview and alert rules."""

from __future__ import annotations

import math
from datetime import timedelta


def stale_after(interval_seconds: int, jitter_seconds: float) -> timedelta:
    """Allow two missed cycles plus configured scheduler jitter and a small margin."""

    if interval_seconds < 1:
        raise ValueError("Collection interval must be positive")
    if jitter_seconds < 0:
        raise ValueError("Collector jitter must not be negative")
    return timedelta(seconds=2 * interval_seconds + math.ceil(jitter_seconds) + 5)
