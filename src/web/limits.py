"""Abuse controls for the public demo (Day 12): per-IP rate limit, daily cap, client IP.

Pure code with injectable clocks, so every rule is tested without sleeping.
"""

from __future__ import annotations

import math
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Protocol


class _HasClient(Protocol):
    client: object
    headers: object


class SlidingWindowLimiter:
    """At most `max_events` per `window_seconds` for each key (for example, a client IP).

    `check(key)` records the event when it is allowed. Memory is bounded: only the newest
    `max_keys` keys are remembered (the oldest-seen key is dropped first).
    """

    def __init__(
        self,
        max_events: int,
        window_seconds: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        max_keys: int = 10_000,
    ) -> None:
        self.max_events = max_events
        self.window = window_seconds
        self.clock = clock
        self.max_keys = max_keys
        self._events: OrderedDict[str, deque[float]] = OrderedDict()

    def check(self, key: str) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds). `retry_after` is 0 when allowed."""
        now = self.clock()
        events = self._events.get(key)
        if events is None:
            events = deque()
            self._events[key] = events
            while len(self._events) > self.max_keys:
                self._events.popitem(last=False)
        while events and events[0] <= now - self.window:
            events.popleft()
        if len(events) >= self.max_events:
            return False, max(1, math.ceil(events[0] + self.window - now))
        events.append(now)
        return True, 0

    @property
    def tracked_keys(self) -> int:
        return len(self._events)


class DailyCap:
    """A global cap of `cap` runs per UTC day. The count resets when the UTC date changes."""

    def __init__(self, cap: int, now: Callable[[], datetime] | None = None) -> None:
        self.cap = cap
        self._now = now or (lambda: datetime.now(UTC))
        self._day = self._now().date()
        self._used = 0

    def _roll(self) -> None:
        today = self._now().date()
        if today != self._day:
            self._day, self._used = today, 0

    def try_acquire(self) -> bool:
        self._roll()
        if self._used >= self.cap:
            return False
        self._used += 1
        return True

    @property
    def remaining(self) -> int:
        self._roll()
        return max(0, self.cap - self._used)

    def seconds_until_reset(self) -> int:
        now = self._now()
        midnight = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), now.tzinfo)
        return max(1, math.ceil((midnight - now).total_seconds()))


def client_ip(request: _HasClient, trusted_proxy: bool) -> str:
    """The caller's IP address.

    With `trusted_proxy`, the FIRST value of `X-Forwarded-For` (the original client). Only turn
    that on behind a proxy that sets the header (Render does): anyone can send the header
    directly, so without such a proxy it would let a visitor choose their own rate-limit key.
    """
    if trusted_proxy:
        forwarded = request.headers.get("x-forwarded-for")  # type: ignore[attr-defined]
        if forwarded:
            first = forwarded.split(",")[0].strip()
            if first:
                return first
    host = getattr(request.client, "host", None)
    return host or "unknown"
