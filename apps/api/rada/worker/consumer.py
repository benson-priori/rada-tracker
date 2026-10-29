import asyncio
import logging
from dataclasses import dataclass

from rada.adapters.clock.port import Clock
from rada.core.errors import error_code
from rada.core.outbox import Drained, Event, Outbox
from rada.worker.metrics import WorkerMetrics

log = logging.getLogger("rada.worker.consumer")

RETRY_EVERY_S = 60.0
CONSUMER_OUTCOMES = ("handled", "skipped", "parked", "retried", "parked_again")


@dataclass(frozen=True, slots=True)
class ConsumerRun:
    claimed: int
    handled: int
    skipped: int
    parked: int
    retried: int
    parked_again: int
    more: bool


class Consumer:
    """One outbox consumer as a loop step. It registers at the head before its first claim, then drains a batch.
    An event parked as poison is logged at error level and counted, and the stream goes on past it. A transient
    failure is raised, so the loop backs off while the dependency is away; only a suspect one (the database answered
    about the statement) counts towards the outbox's `max_suspect`. Every
    `retry_every` seconds it also makes a pass over the events an operator released."""

    def __init__(
        self, outbox: Outbox, *, batch: int, clock: Clock, metrics: WorkerMetrics, retry_every: float = RETRY_EVERY_S
    ):
        if batch < 1 or retry_every <= 0:
            raise ValueError("consumer_invalid")
        self.outbox = outbox
        self.batch = batch
        self.clock = clock
        self.metrics = metrics
        self.retry_every = retry_every
        self._registered = False
        self._retried_at: float | None = None
        metrics.consumer_started(outbox.consumer)

    @property
    def name(self) -> str:
        return f"outbox:{self.outbox.consumer}"

    async def step(self, stop: asyncio.Event) -> ConsumerRun:
        if not self._registered:
            await self.outbox.register("head")
            self._registered = True
            log.info("outbox consumer started", extra={"event": "outbox.started", "consumer": self.outbox.consumer})
        drained = await self.outbox.drain_once(self.batch, stop)
        if drained.failed is not None and drained.error is not None:
            self._failed(drained, drained.failed, drained.error)
        retried = again = 0
        if not stop.is_set() and self._retry_due():
            out = await self.outbox.retry_parked(self.batch)
            retried, again = out.done, out.parked_again
        return ConsumerRun(
            drained.claimed,
            drained.handled,
            drained.skipped,
            int(drained.poisoned),
            retried,
            again,
            more=drained.failed is None and drained.claimed >= self.batch,
        )

    def _failed(self, drained: Drained, event: Event, error: BaseException) -> None:
        if drained.transient:
            raise error
        fields = {
            "consumer": self.outbox.consumer,
            "event_id": event.id,
            "type": event.type,
            "attempts": drained.attempts,
            "suspect": drained.suspect,
            "error": error_code(error),
        }
        if drained.poisoned:
            self.metrics.outbox_parked.labels(self.outbox.consumer).inc()
            log.error("outbox event parked", extra={"event": "outbox.poisoned", **fields})
        else:
            log.warning("outbox handler failed", extra={"event": "outbox.handler_failed", **fields})

    def _retry_due(self) -> bool:
        now = self.clock.monotonic()
        if self._retried_at is not None and now - self._retried_at < self.retry_every:
            return False
        self._retried_at = now
        return True


def consumer_counts(run: ConsumerRun) -> dict[str, int]:
    return {outcome: getattr(run, outcome) for outcome in CONSUMER_OUTCOMES}
