import asyncio
import random
from dataclasses import dataclass

import pytest

from rada.adapters.clock import FakeClock, SystemClock
from rada.core.errors import DbUnavailable, Invalid
from rada.worker.loop import Loop
from rada.worker.timing import BACKOFF_CAP_S
from tests.worker.support import AT, metrics, records, sample, stop_after


@dataclass(frozen=True)
class Run:
    sent: int
    more: bool


def loop(step, clock=None, interval: float = 5.0, timeout: float = 60.0, report=None):
    ops, wm = metrics()
    clock = clock or FakeClock(AT)
    built = Loop(
        "t", step, interval=interval, timeout=timeout, clock=clock, metrics=wm, rng=random.Random(2), report=report
    )
    return built, clock, ops


async def test_a_full_batch_runs_again_at_once_and_a_short_one_waits_the_interval():
    stop = asyncio.Event()

    async def then(call: int) -> Run:
        return Run(1, more=call in (1, 2))

    lp, clock, _ = loop(stop_after(4, stop, then))
    await lp.run(stop)
    assert clock.sleeps == [5.0]


async def test_a_transient_failure_backs_off_and_any_other_waits_the_interval(caplog):
    stop = asyncio.Event()
    errors = [DbUnavailable("down"), DbUnavailable("down"), DbUnavailable("down"), Invalid("x", code="bad")]

    async def then(call: int) -> Run:
        if errors:
            raise errors.pop(0)
        return Run(0, more=False)

    lp, clock, ops = loop(stop_after(5, stop, then))
    await lp.run(stop)
    b1, b2, b3, after_invalid = clock.sleeps
    assert (0.5 <= b1 <= 1, 1 <= b2 <= 2, 2 <= b3 <= 4, after_invalid) == (True, True, True, 5.0)
    assert sample(ops, "rada_worker_loop_failures_total", loop="t") == 4
    assert [(r.error, r.transient) for r in records(caplog, "worker.loop.failed")] == [
        ("db_unavailable", True),
        ("db_unavailable", True),
        ("db_unavailable", True),
        ("bad", False),
    ]
    assert lp.failures == 0


async def test_the_loop_never_dies_of_an_exception_in_its_step_or_its_report():
    stop = asyncio.Event()

    async def then(call: int) -> Run:
        if call == 1:
            raise RuntimeError("bug")
        return Run(2, more=False)

    def report(run: Run) -> dict[str, int]:
        if run.sent == 2 and not stop.is_set():
            raise KeyError("bug in the report")
        return {"sent": run.sent}

    lp, clock, ops = loop(stop_after(3, stop, then), report=report)
    await lp.run(stop)
    assert sample(ops, "rada_worker_loop_failures_total", loop="t") == 2
    assert sample(ops, "rada_worker_items_total", loop="t", outcome="sent") == 2


async def test_a_step_past_its_timeout_is_a_failure():
    async def hang(stop: asyncio.Event) -> Run:
        await asyncio.sleep(10)
        return Run(0, more=False)

    lp, _, ops = loop(hang, timeout=0.01)
    assert await lp.run_once(asyncio.Event()) == 5.0
    assert sample(ops, "rada_worker_loop_failures_total", loop="t") == 1


async def test_the_report_counts_each_outcome_and_skips_zeros():
    async def step(stop: asyncio.Event) -> Run:
        return Run(3, more=False)

    lp, _, ops = loop(step, report=lambda r: {"sent": r.sent, "failed": 0})
    await lp.run_once(asyncio.Event())
    await lp.run_once(asyncio.Event())
    assert sample(ops, "rada_worker_items_total", loop="t", outcome="sent") == 6
    assert sample(ops, "rada_worker_items_total", loop="t", outcome="failed") is None


async def test_a_loop_is_alive_while_its_heartbeat_is_recent():
    async def step(stop: asyncio.Event) -> Run:
        return Run(0, more=False)

    lp, clock, _ = loop(step, interval=5, timeout=60)
    assert lp.stale_after == max(5, BACKOFF_CAP_S) + 60
    await lp.run_once(asyncio.Event())
    clock.advance(lp.stale_after)
    assert lp.alive()
    clock.advance(1)
    assert not lp.alive()
    await lp.run_once(asyncio.Event())
    assert lp.alive()


async def test_a_stop_cuts_the_idle_wait_short():
    stop = asyncio.Event()

    async def step(s: asyncio.Event) -> Run:
        asyncio.get_running_loop().call_later(0.01, stop.set)
        return Run(0, more=False)

    lp, _, _ = loop(step, clock=SystemClock(), interval=30)
    await asyncio.wait_for(lp.run(stop), 2)


async def test_a_result_without_more_waits_the_interval():
    async def step(stop: asyncio.Event) -> int:
        return 3

    assert await loop(step)[0].run_once(asyncio.Event()) == 5.0


@pytest.mark.parametrize("kw", [{"interval": 0}, {"timeout": 0}])
def test_impossible_loop_settings_fail_when_built(kw):
    async def step(stop: asyncio.Event) -> None: ...

    with pytest.raises(ValueError, match="loop_invalid"):
        loop(step, **kw)
