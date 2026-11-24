import asyncio
import logging
from collections.abc import Sequence
from typing import Protocol

from rada.adapters.closing import Closer, close_all
from rada.worker.metrics import WorkerMetrics

log = logging.getLogger("rada.worker.supervisor")


class Runnable(Protocol):
    @property
    def name(self) -> str: ...

    def alive(self) -> bool: ...

    async def run(self, stop: asyncio.Event) -> None: ...


class NotAlive(RuntimeError):
    pass


class PartEnded(RuntimeError):
    pass


class Supervisor:
    """Starts every loop and job in its own task, answers readiness, and stops them. A part is alive while its task
    runs and the part says it is on time (a loop's heartbeat). Stopping sets the stop event, so no service starts a
    new item, gives the work in flight `grace` seconds, then cancels what is left: every interruption is safe by
    construction (ADR-0034 section 5). Once the parts are done, `close` closes the adapters they used (`closers`)."""

    def __init__(
        self,
        parts: Sequence[Runnable],
        metrics: WorkerMetrics,
        closers: Sequence[Closer] = (),
    ):
        names = [p.name for p in parts]
        if len(set(names)) != len(names):
            raise ValueError("duplicate_part_name")
        self.parts = list(parts)
        self.metrics = metrics
        self.closers = list(closers)
        self.stopping = asyncio.Event()
        self._tasks: dict[str, asyncio.Task[None]] = {}
        for part in self.parts:
            metrics.watch(part.name, lambda part=part: self._alive(part))

    @property
    def names(self) -> list[str]:
        return [p.name for p in self.parts]

    def start(self, stop: asyncio.Event | None = None) -> None:
        if self._tasks:
            raise RuntimeError("already_started")
        if stop is not None:
            self.stopping = stop
        for part in self.parts:
            task = asyncio.create_task(part.run(self.stopping), name=f"worker:{part.name}")
            task.add_done_callback(self._ended)
            self._tasks[part.name] = task
        log.info("worker started", extra={"event": "worker.started", "parts": self.names})

    async def run_until(self, stop: asyncio.Event) -> None:
        """Starts the parts, then returns when `stop` is set. A part that ends first (a bug, or a `BaseException` a
        loop does not catch) raises `PartEnded` naming it, so the process exits and its unit restarts every part,
        instead of living on with that part dead."""
        self.start(stop)
        stopped = asyncio.ensure_future(stop.wait())
        try:
            await asyncio.wait({stopped, *self._tasks.values()}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            stopped.cancel()
        if not stop.is_set():
            ended = sorted(name for name, task in self._tasks.items() if task.done())
            raise PartEnded(f"worker_part_ended: {', '.join(ended)}")

    async def close(self) -> None:
        """Closes the adapters through `close_all`, all at once and within its bound; called after `stop`, or
        without it when the parts never started. One that fails or hangs is logged with only its error type, and the
        rest still close."""
        await close_all(self.closers, "worker")

    async def stop(self, grace: float) -> bool:
        """True when every part finished within `grace`; False when some had to be cancelled."""
        self.stopping.set()
        tasks = list(self._tasks.values())
        if not tasks:
            return True
        _, pending = await asyncio.wait(tasks, timeout=grace)
        for task in pending:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        cancelled = sorted(t.get_name().removeprefix("worker:") for t in pending)
        log.info(
            "worker stopped",
            extra={"event": "worker.stopped", "cancelled": cancelled, "grace_seconds": grace},
        )
        return not pending

    def alive(self) -> dict[str, bool]:
        return {part.name: self._alive(part) for part in self.parts}

    def healthy(self) -> bool:
        """Every part alive: the synchronous form of `check`, for a heartbeat that asks without awaiting."""
        return all(self.alive().values())

    async def check(self) -> None:
        """The readiness check: raises, naming the parts that are not alive."""
        dead = sorted(name for name, ok in self.alive().items() if not ok)
        if dead:
            raise NotAlive(", ".join(dead))

    def _alive(self, part: Runnable) -> bool:
        task = self._tasks.get(part.name)
        return task is not None and not task.done() and part.alive()

    def _ended(self, task: asyncio.Task[None]) -> None:
        if task.cancelled() or self.stopping.is_set():
            return
        error = task.exception()
        log.error(
            "worker part ended",
            extra={
                "event": "worker.part_ended",
                "part": task.get_name().removeprefix("worker:"),
                "error": type(error).__name__ if error else None,
            },
        )
