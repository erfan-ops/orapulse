"""Bounded in-process throttle for repeated failed sign-in attempts."""

from __future__ import annotations

from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from math import ceil
from threading import Lock
from time import monotonic

_MAX_TRACKED_ENTRIES = 4_096


@dataclass(slots=True)
class _Attempts:
    """Failure instants for one (client, username) pair, oldest first."""

    instants: deque[float] = field(default_factory=deque)


def _normalize_key(host: str | None, username: str) -> tuple[str, str]:
    safe_host = (host or "unknown").strip()[:253] or "unknown"
    safe_username = username.strip().casefold()[:128]
    return safe_host, safe_username


class LoginThrottle:
    """Bound failed-login records per client/username without persisting secrets.

    The throttle is intentionally process-local: it slows repeated online guessing from one
    client, while a reverse proxy remains the right place for fleet-wide rate limiting. Keys
    include the username so one noisy client cannot lock every account out.
    """

    def __init__(
        self,
        *,
        max_failures: int = 10,
        window_seconds: int = 900,
        max_entries: int = _MAX_TRACKED_ENTRIES,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        if not 1 <= max_failures <= 100:
            raise ValueError("Login failure limit must be between 1 and 100")
        if not 60 <= window_seconds <= 86_400:
            raise ValueError("Login failure window must be between 60 and 86400 seconds")
        if not 1 <= max_entries <= 65_536:
            raise ValueError("Login throttle entry limit is outside supported bounds")
        self._max_failures = max_failures
        self._window_seconds = window_seconds
        self._max_entries = max_entries
        self._clock = clock
        self._entries: OrderedDict[tuple[str, str], _Attempts] = OrderedDict()
        self._lock = Lock()

    def retry_after(self, host: str | None, username: str) -> int | None:
        """Return whole seconds until another attempt is allowed, or None when allowed now."""

        key = _normalize_key(host, username)
        with self._lock:
            attempts = self._entries.get(key)
            if attempts is None:
                return None
            self._prune(attempts)
            if not attempts.instants:
                del self._entries[key]
                return None
            if len(attempts.instants) < self._max_failures:
                return None
            remaining = attempts.instants[0] + self._window_seconds - self._clock()
            return max(1, ceil(remaining))

    def record_failure(self, host: str | None, username: str) -> None:
        """Record one failed authentication attempt for a client/username pair."""

        key = _normalize_key(host, username)
        instant = self._clock()
        with self._lock:
            attempts = self._entries.get(key)
            if attempts is None:
                while len(self._entries) >= self._max_entries:
                    self._entries.popitem(last=False)
                attempts = self._entries[key] = _Attempts()
            else:
                self._entries.move_to_end(key)
            self._prune(attempts, now=instant)
            attempts.instants.append(instant)

    def record_success(self, host: str | None, username: str) -> None:
        """Clear prior failures after a successful sign-in."""

        key = _normalize_key(host, username)
        with self._lock:
            self._entries.pop(key, None)

    def _prune(self, attempts: _Attempts, *, now: float | None = None) -> None:
        boundary = (self._clock() if now is None else now) - self._window_seconds
        while attempts.instants and attempts.instants[0] <= boundary:
            attempts.instants.popleft()


__all__ = ["LoginThrottle"]
