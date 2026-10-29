import asyncio
import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from rada.adapters.clock.port import Clock
from rada.adapters.errors import Temporary
from rada.core.outbox import retryable

BACKOFF_BASE_S = 1.0
BACKOFF_CAP_S = 30.0


@dataclass(frozen=True, slots=True)
class Every:
    """Run, then wait `seconds` after the run ends; the first run comes at start-up."""

    seconds: float

    def __post_init__(self) -> None:
        if not 0 < self.seconds < float("inf"):
            raise ValueError("interval_invalid")

    @property
    def period(self) -> float:
        return self.seconds

    def first(self, now: datetime) -> float:
        return 0.0

    def next(self, now: datetime) -> float:
        return self.seconds


@dataclass(frozen=True, slots=True)
class Daily:
    """Once a day at `hour:minute` UTC. Nairobi keeps no daylight saving, so a UTC time is always the same local
    time. A process that starts after today's time waits for tomorrow's."""

    hour: int
    minute: int = 0

    def __post_init__(self) -> None:
        if not (0 <= self.hour <= 23 and 0 <= self.minute <= 59):
            raise ValueError("daily_time_invalid")

    @property
    def period(self) -> float:
        return 86400.0

    def first(self, now: datetime) -> float:
        return self.next(now)

    def next(self, now: datetime) -> float:
        now = now.astimezone(UTC)
        at = now.replace(hour=self.hour, minute=self.minute, second=0, microsecond=0)
        if at <= now:
            at += timedelta(days=1)
        return (at - now).total_seconds()


Schedule = Every | Daily


def transient(exc: BaseException) -> bool:
    """A failure that says nothing about the work itself: the database busy or away, or a dependency's temporary
    error. Only these are retried early; an adapter's `Indeterminate` never is."""
    return retryable(exc) or isinstance(exc, Temporary)


def backoff(failures: int, rng: random.Random, cap: float = BACKOFF_CAP_S) -> float:
    """Exponential from 1 s, capped, with the upper half jittered so workers that failed together spread out."""
    ceiling = min(cap, BACKOFF_BASE_S * 2 ** max(0, failures - 1))
    return ceiling / 2 + rng.uniform(0, ceiling / 2)


async def pause(clock: Clock, seconds: float, stop: asyncio.Event) -> bool:
    """Sleeps on the injected clock unless `stop` is set first. True when stopped."""
    if stop.is_set():
        return True
    sleeping = asyncio.ensure_future(clock.sleep(seconds))
    stopping = asyncio.ensure_future(stop.wait())
    try:
        await asyncio.wait({sleeping, stopping}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in (sleeping, stopping):
            task.cancel()
        await asyncio.gather(sleeping, stopping, return_exceptions=True)
    return stop.is_set()
