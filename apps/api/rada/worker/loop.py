import asyncio
import logging
import random
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

from rada.adapters.clock.port import Clock
from rada.core.errors import error_code
from rada.worker.metrics import WorkerMetrics
from rada.worker.timing import BACKOFF_CAP_S, backoff, pause, transient

log = logging.getLogger("rada.worker.loop")

Step = Callable[[asyncio.Event], Awaitable[Any]]
Report = Callable[[Any], Mapping[str, int]]


class Loop:
    """Calls a service's `run_once` for as long as the worker runs. Again at once while the result says `more`, else
    after `interval`, which a stop cuts short. A failing step is logged with its code, counted, and followed by
    exponential backoff when transient, by `interval` otherwise; the loop never dies of an `Exception`. Each step
    runs under `timeout`. `report` turns a result into counts by outcome for `rada_worker_items_total`, and each of
    `outcomes` has its series at 0 from the start, so `increase()` sees the first one after a restart."""

    def __init__(
        self,
        name: str,
        step: Step,
        *,
        interval: float,
        timeout: float,
        clock: Clock,
        metrics: WorkerMetrics,
        rng: random.Random,
        report: Report | None = None,
        outcomes: Sequence[str] = (),
    ):
        if interval <= 0 or timeout <= 0:
            raise ValueError(f"loop_invalid: {name}")
        self.name = name
        self.step = step
        self.interval = interval
        self.timeout = timeout
        self.clock = clock
        self.metrics = metrics
        self.rng = rng
        self.report = report
        self.heartbeat = clock.monotonic()
        self.failures = 0
        metrics.loop_started(name, outcomes)

    @property
    def stale_after(self) -> float:
        """The longest a healthy loop goes between step ends: the longest pause plus the longest step."""
        return max(self.interval, BACKOFF_CAP_S) + self.timeout

    def alive(self) -> bool:
        return self.clock.monotonic() - self.heartbeat <= self.stale_after

    async def run(self, stop: asyncio.Event) -> None:
        self.heartbeat = self.clock.monotonic()
        while not stop.is_set():
            delay = await self.run_once(stop)
            if delay == 0:
                await asyncio.sleep(0)
            elif await pause(self.clock, delay, stop):
                break

    async def run_once(self, stop: asyncio.Event) -> float:
        """One step; returns how long to wait before the next."""
        try:
            async with asyncio.timeout(self.timeout):
                result = await self.step(stop)
            tally = self.report(result) if self.report is not None else {}
            more = getattr(result, "more", False) is True
        except Exception as e:
            self.heartbeat = self.clock.monotonic()
            self.failures += 1
            self.metrics.loop_failed(self.name)
            log.warning(
                "loop step failed",
                extra={
                    "event": "worker.loop.failed",
                    "loop": self.name,
                    "error": error_code(e),
                    "transient": transient(e),
                    "failures": self.failures,
                },
            )
            return backoff(self.failures, self.rng) if transient(e) else self.interval
        self.heartbeat = self.clock.monotonic()
        self.failures = 0
        self.metrics.counted(self.name, tally)
        return 0.0 if more else self.interval
