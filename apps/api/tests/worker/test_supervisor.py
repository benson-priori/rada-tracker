import asyncio
import random

import pytest

from rada.adapters.clock import SystemClock
from rada.core.errors import Invalid
from rada.worker.loop import Loop
from rada.worker.scheduler import Job, JobRunner
from rada.worker.supervisor import NotAlive, PartEnded, Supervisor
from rada.worker.timing import Every
from tests.worker.support import metrics, records, sample


class Part:
    """A part that runs until stopped, or ignores the stop when `stubborn`, or dies when `dies`."""

    def __init__(self, name: str, *, stubborn: bool = False, dies: bool = False, on_time: bool = True):
        self.name = name
        self.stubborn = stubborn
        self.dies = dies
        self.on_time = on_time
        self.finished = False

    def alive(self) -> bool:
        return self.on_time

    async def run(self, stop: asyncio.Event) -> None:
        if self.dies:
            raise SystemError("native crash")
        if self.stubborn:
            await asyncio.sleep(60)
        await stop.wait()
        self.finished = True


async def started(parts: list[Part]) -> tuple[Supervisor, asyncio.Event, asyncio.Task]:
    _, wm = metrics()
    sup = Supervisor(parts, wm)
    stop = asyncio.Event()
    task = asyncio.create_task(sup.run_until(stop))
    await asyncio.sleep(0.01)
    return sup, stop, task


async def test_a_stop_lets_every_part_finish_within_the_grace():
    parts = [Part("a"), Part("b")]
    sup, stop, task = await started(parts)
    await sup.check()
    assert sup.healthy() is True
    stop.set()
    await task
    assert await sup.stop(grace=1.0) is True
    assert all(p.finished for p in parts)


async def test_a_part_that_does_not_finish_in_the_grace_is_cancelled():
    calm, slow = Part("calm"), Part("slow", stubborn=True)
    sup, stop, task = await started([calm, slow])
    stop.set()
    await task
    t0 = asyncio.get_running_loop().time()
    assert await sup.stop(grace=0.05) is False
    assert asyncio.get_running_loop().time() - t0 < 1
    assert (calm.finished, slow.finished) == (True, False)


async def test_the_shutdown_names_what_it_cancelled(caplog):
    caplog.set_level("INFO", logger="rada.worker.supervisor")
    sup, stop, task = await started([Part("calm"), Part("slow", stubborn=True)])
    await sup.stop(grace=0.05)
    await task
    (line,) = records(caplog, "worker.stopped")
    assert line.cancelled == ["slow"]


async def test_readiness_names_a_part_whose_task_died_or_that_is_late(caplog):
    late = Part("late")
    sup, stop, task = await started([Part("fine"), Part("dead", dies=True), late])
    with pytest.raises(PartEnded, match=r"^worker_part_ended: dead$"):
        await asyncio.wait_for(task, 1)
    late.on_time = False
    with pytest.raises(NotAlive, match=r"^dead, late$"):
        await sup.check()
    assert sup.alive() == {"fine": True, "dead": False, "late": False}
    assert sup.healthy() is False
    (line,) = records(caplog, "worker.part_ended")
    assert (line.part, line.error) == ("dead", "SystemError")
    await sup.stop(grace=0.5)


class Returns(Part):
    async def run(self, stop: asyncio.Event) -> None:
        return None


@pytest.mark.parametrize("ended", [Part("dead", dies=True), Returns("returned")])
async def test_a_part_that_ends_while_the_worker_runs_ends_the_run_so_the_unit_restarts_every_part(ended):
    fine = Part("fine")
    sup, stop, task = await started([fine, ended])
    with pytest.raises(PartEnded, match=rf"^worker_part_ended: {ended.name}$"):
        await asyncio.wait_for(task, 1)
    assert sup.alive() == {"fine": True, ended.name: False}
    assert await sup.stop(grace=0.5) is True
    assert fine.finished


async def test_a_run_stopped_on_purpose_returns_without_raising():
    sup, stop, task = await started([Part("fine")])
    stop.set()
    await asyncio.wait_for(task, 1)
    assert await sup.stop(grace=0.5) is True


async def test_each_part_reports_alive_as_a_gauge():
    ops, wm = metrics()
    late = Part("late", on_time=False)
    sup = Supervisor([Part("fine"), late], wm)
    assert sample(ops, "rada_worker_loop_alive", loop="fine") == 0
    stop = asyncio.Event()
    sup.start(stop)
    await asyncio.sleep(0)
    assert sample(ops, "rada_worker_loop_alive", loop="fine") == 1
    assert sample(ops, "rada_worker_loop_alive", loop="late") == 0
    await sup.stop(grace=0.5)
    assert sample(ops, "rada_worker_loop_alive", loop="fine") == 0


async def test_a_failing_job_never_delays_another():
    """One job always fails and another hangs past its interval; a third still runs on its own schedule."""
    ops, wm = metrics()
    clock, rng = SystemClock(), random.Random(1)
    failed, worked = asyncio.Event(), asyncio.Event()
    runs = {"fails": 0, "works": 0}

    async def fails(stop: asyncio.Event) -> None:
        runs["fails"] += 1
        if runs["fails"] >= 3:
            failed.set()
        raise Invalid("always", code="always_bad")

    async def works(stop: asyncio.Event) -> int:
        runs["works"] += 1
        if runs["works"] >= 3:
            worked.set()
        return 1

    async def hangs(stop: asyncio.Event) -> int:
        await asyncio.sleep(60)
        return 1

    jobs = [
        JobRunner(Job("t.fails", fails, Every(0.01)), clock, wm, rng),
        JobRunner(Job("t.works", works, Every(0.01)), clock, wm, rng),
        JobRunner(Job("t.hangs", hangs, Every(0.01), timeout=30), clock, wm, rng),
    ]
    sup = Supervisor(jobs, wm)
    sup.start(asyncio.Event())
    await asyncio.wait_for(asyncio.gather(failed.wait(), worked.wait()), 10)
    assert await sup.stop(grace=0.05) is False
    assert sample(ops, "rada_job_runs_total", job="t.works", result="ok") >= 3
    assert sample(ops, "rada_job_runs_total", job="t.fails", result="fail") >= 3
    assert sample(ops, "rada_job_runs_total", job="t.hangs", result="ok") == 0


async def test_a_loop_cancelled_mid_step_ends_without_raising():
    _, wm = metrics()

    async def step(stop: asyncio.Event) -> None:
        await asyncio.sleep(60)

    lp = Loop("busy", step, interval=1, timeout=120, clock=SystemClock(), metrics=wm, rng=random.Random(0))
    sup = Supervisor([lp], wm)
    sup.start()
    await asyncio.sleep(0.01)
    assert await sup.stop(grace=0.01) is False


def test_two_parts_with_one_name_are_refused():
    _, wm = metrics()
    with pytest.raises(ValueError, match="duplicate_part_name"):
        Supervisor([Part("a"), Part("a")], wm)


async def test_a_supervisor_starts_once():
    _, wm = metrics()
    sup = Supervisor([Part("a")], wm)
    sup.start()
    with pytest.raises(RuntimeError, match="already_started"):
        sup.start()
    await sup.stop(grace=0.5)


async def test_the_adapters_close_once_the_parts_are_done_even_when_one_had_to_be_cancelled():
    calm, slow = Part("calm"), Part("slow", stubborn=True)
    seen: list[tuple[str, bool]] = []

    def closer(name: str):
        async def close() -> None:
            seen.append((name, calm.finished))

        return close

    _, wm = metrics()
    sup = Supervisor([calm, slow], wm, [closer("notice"), closer("security")])
    sup.start()
    assert await sup.stop(grace=0.05) is False
    assert seen == []
    await sup.close()
    assert seen == [("notice", True), ("security", True)]


async def test_a_supervisor_that_never_started_still_closes_its_adapters():
    closed: list[str] = []

    async def close() -> None:
        closed.append("sms")

    _, wm = metrics()
    await Supervisor([Part("a")], wm, [close]).close()
    assert closed == ["sms"]


async def test_an_adapter_that_fails_to_close_is_logged_as_the_workers_and_the_rest_still_close(caplog):
    """The bound and the closing at once are `close_all`'s, tested in `tests/adapters/test_closing.py`."""
    caplog.set_level("WARNING", logger="rada.adapters")
    closed: list[str] = []

    async def bad() -> None:
        raise OSError("socket already gone")

    async def good() -> None:
        closed.append("security")

    _, wm = metrics()
    await Supervisor([Part("a")], wm, [bad, good]).close()
    assert closed == ["security"]
    (line,) = records(caplog, "worker.close_failed")
    assert line.error == "OSError"
