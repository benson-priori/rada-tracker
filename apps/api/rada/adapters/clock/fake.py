import asyncio
from datetime import UTC, datetime, timedelta


class FakeClock:
    name = "fake"

    def __init__(self, start: datetime | None = None, monotonic_start: float = 1000.0):
        if start is not None and start.tzinfo is None:
            raise ValueError("FakeClock needs an aware datetime")
        self._now = start or datetime(2026, 1, 1, tzinfo=UTC)
        self._mono = monotonic_start
        self.sleeps: list[float] = []

    def now(self) -> datetime:
        return self._now

    def monotonic(self) -> float:
        return self._mono

    def advance(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("time only moves forward")
        self._now += timedelta(seconds=seconds)
        self._mono += seconds

    def set(self, at: datetime) -> None:
        if at.tzinfo is None:
            raise ValueError("FakeClock needs an aware datetime")
        delta = (at - self._now).total_seconds()
        if delta < 0:
            raise ValueError("time only moves forward")
        self.advance(delta)

    async def sleep(self, seconds: float) -> None:
        seconds = max(0.0, seconds)
        self.sleeps.append(seconds)
        await asyncio.sleep(0)
        self.advance(seconds)
