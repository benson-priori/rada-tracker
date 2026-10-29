import asyncio
import logging
import random
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import asdict, dataclass, is_dataclass
from typing import Any

from rada.adapters.clock.port import Clock
from rada.core.errors import error_code
from rada.worker.metrics import WorkerMetrics
from rada.worker.timing import BACKOFF_CAP_S, Schedule, backoff, pause, transient

log = logging.getLogger("rada.worker.scheduler")

JOB_TIMEOUT_S = 90.0
"""Above the worker role's client-side limit (the 60 s statement timeout plus 1 s), so a slow procedure surfaces as
the database's own error first."""


@dataclass(frozen=True, slots=True)
class Job:
    """One scheduled call. `run` gets the stop event, for a job that works through items. `repeat_while` says, from
    a result, that the batch was full: the job is called again at once, at most `repeat_max` calls in a run, each
    under its own `timeout`. A transient failure is retried early, `retries` times at most, with backoff capped at
    the schedule's period; any other failure waits for the next run."""

    name: str
    run: Callable[[asyncio.Event], Awaitable[object]]
    schedule: Schedule
    timeout: float = JOB_TIMEOUT_S
    jitter: float = 0.0
    repeat_while: Callable[[Any], bool] | None = None
    repeat_max: int = 10
    retries: int = 5

    def __post_init__(self) -> None:
        if self.timeout <= 0 or self.jitter < 0 or self.repeat_max < 1 or self.retries < 0:
            raise ValueError(f"job_invalid: {self.name}")


class JobRunner:
    """Runs one job on its schedule until stopped, in its own task: one run at a time, and a failing or slow job
    never delays another."""

    def __init__(self, job: Job, clock: Clock, metrics: WorkerMetrics, rng: random.Random):
        self.job = job
        self.clock = clock
        self.metrics = metrics
        self.rng = rng
        metrics.job_started(job.name, job.schedule.period)

    @property
    def name(self) -> str:
        return self.job.name

    def alive(self) -> bool:
        return True

    async def run(self, stop: asyncio.Event) -> None:
        job = self.job
        delay = job.schedule.first(self.clock.now()) + self._jitter()
        failures = 0
        while not await pause(self.clock, delay, stop):
            error = await self.run_once(stop)
            if error is not None and transient(error) and failures < job.retries:
                failures += 1
                delay = backoff(failures, self.rng, cap=min(BACKOFF_CAP_S, job.schedule.period))
                continue
            failures = 0
            delay = job.schedule.next(self.clock.now()) + self._jitter()

    async def run_once(self, stop: asyncio.Event) -> Exception | None:
        """One run: the call, repeated while the job says its batch was full. Returns the failure, if any."""
        job = self.job
        for call in range(1, job.repeat_max + 1):
            started = self.clock.monotonic()
            try:
                async with asyncio.timeout(job.timeout):
                    result = await job.run(stop)
                again = job.repeat_while is not None and job.repeat_while(result)
            except Exception as e:
                seconds = self.clock.monotonic() - started
                self.metrics.job_ran(job.name, seconds, None)
                log.warning(
                    "job failed",
                    extra={
                        "event": "worker.job",
                        "job": job.name,
                        "result": "fail",
                        "error": error_code(e),
                        "transient": transient(e),
                        "call": call,
                        "seconds": round(seconds, 3),
                    },
                )
                return e
            seconds = self.clock.monotonic() - started
            self.metrics.job_ran(job.name, seconds, self.clock.now())
            log.info(
                "job ran",
                extra={
                    "event": "worker.job",
                    "job": job.name,
                    "result": "ok",
                    "call": call,
                    "seconds": round(seconds, 3),
                    "counts": counts(result),
                },
            )
            if not again or stop.is_set():
                break
        return None

    def _jitter(self) -> float:
        return self.rng.uniform(0, self.job.jitter) if self.job.jitter else 0.0


def counts(result: object) -> dict[str, Any]:
    """A result as log fields: a dataclass's fields, a mapping as it is, a bare number as `count`."""
    if is_dataclass(result) and not isinstance(result, type):
        return asdict(result)
    if isinstance(result, Mapping):
        return dict(result)
    if isinstance(result, int | float) and not isinstance(result, bool):
        return {"count": result}
    return {}
