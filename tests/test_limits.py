"""Abuse controls with fake clocks (Day 12). No sleeping, no network."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from src.web.limits import DailyCap, SlidingWindowLimiter, client_ip


class Clock:
    def __init__(self, start=1000.0):
        self.now = start

    def __call__(self):
        return self.now


# ---------- SlidingWindowLimiter ----------


def test_five_per_minute_then_blocked_with_a_retry_time():
    clock = Clock()
    limiter = SlidingWindowLimiter(5, 60, clock=clock)
    for _ in range(5):
        assert limiter.check("a") == (True, 0)
        clock.now += 1
    allowed, retry = limiter.check("a")
    assert not allowed and retry == 55  # the first event (t=1000) expires at 1060, now 1005


def test_allowed_again_when_the_window_has_passed():
    clock = Clock()
    limiter = SlidingWindowLimiter(2, 60, clock=clock)
    assert limiter.check("a")[0] and limiter.check("a")[0] and not limiter.check("a")[0]
    clock.now += 60
    assert limiter.check("a") == (True, 0)


def test_a_blocked_request_is_not_counted_and_the_window_slides():
    clock = Clock()
    limiter = SlidingWindowLimiter(2, 60, clock=clock)
    limiter.check("a")  # t=1000
    clock.now += 30
    limiter.check("a")  # t=1030
    clock.now += 5
    assert not limiter.check("a")[0]  # blocked at 1035, not recorded
    clock.now += 26  # 1061: the first event has expired
    assert limiter.check("a")[0]
    assert not limiter.check("a")[0]  # events at 1030 and 1061


def test_keys_are_independent():
    limiter = SlidingWindowLimiter(1, 60, clock=Clock())
    assert limiter.check("a")[0] and not limiter.check("a")[0]
    assert limiter.check("b")[0]


def test_retry_after_is_at_least_one_second():
    clock = Clock()
    limiter = SlidingWindowLimiter(1, 60, clock=clock)
    limiter.check("a")
    clock.now += 59.9
    assert limiter.check("a") == (False, 1)


def test_memory_is_bounded_by_dropping_the_oldest_keys():
    limiter = SlidingWindowLimiter(1, 60, clock=Clock(), max_keys=3)
    for key in ("a", "b", "c", "d"):
        limiter.check(key)
    assert limiter.tracked_keys == 3
    assert limiter.check("a")[0]  # "a" was forgotten, so it is allowed again


# ---------- DailyCap ----------


class UtcClock:
    def __init__(self, when):
        self.when = when

    def __call__(self):
        return self.when


def test_the_cap_blocks_at_n_and_counts_down():
    cap = DailyCap(2, now=UtcClock(datetime(2026, 12, 13, 10, 0, tzinfo=UTC)))
    assert cap.remaining == 2
    assert cap.try_acquire() and cap.try_acquire() and not cap.try_acquire()
    assert cap.remaining == 0


def test_the_cap_resets_after_midnight_utc():
    clock = UtcClock(datetime(2026, 12, 13, 23, 59, tzinfo=UTC))
    cap = DailyCap(1, now=clock)
    assert cap.try_acquire() and not cap.try_acquire()
    clock.when += timedelta(minutes=2)  # 00:01 the next day
    assert cap.remaining == 1 and cap.try_acquire()


def test_seconds_until_reset():
    cap = DailyCap(1, now=UtcClock(datetime(2026, 12, 13, 23, 0, tzinfo=UTC)))
    assert cap.seconds_until_reset() == 3600
    cap = DailyCap(1, now=UtcClock(datetime(2026, 12, 13, 0, 0, 0, tzinfo=UTC)))
    assert cap.seconds_until_reset() == 86400


# ---------- client_ip ----------


def request(forwarded=None, host="10.0.0.9", client=True):
    headers = {"x-forwarded-for": forwarded} if forwarded else {}
    return SimpleNamespace(headers=headers, client=SimpleNamespace(host=host) if client else None)


@pytest.mark.parametrize(
    ("trusted", "forwarded", "expected"),
    [
        (False, None, "10.0.0.9"),
        (False, "1.2.3.4", "10.0.0.9"),  # the header is ignored without a trusted proxy
        (True, None, "10.0.0.9"),
        (True, "1.2.3.4", "1.2.3.4"),
        (True, " 1.2.3.4 , 10.1.1.1, 10.2.2.2", "1.2.3.4"),  # multi-hop: the first value
        (True, " , 5.6.7.8", "10.0.0.9"),  # an empty first value falls back to the socket
    ],
)
def test_client_ip(trusted, forwarded, expected):
    assert client_ip(request(forwarded), trusted) == expected


def test_client_ip_without_a_client_is_unknown():
    assert client_ip(request(client=False), False) == "unknown"
