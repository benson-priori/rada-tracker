import asyncio
import json
import logging
import random
from dataclasses import dataclass
from itertools import pairwise

import pytest

from rada.adapters.clock import FakeClock
from rada.core.errors import DbBusy, Invalid
from rada.worker.scheduler import Job, JobRunner, counts
from rada.worker.timing import Daily, Every
from tests.worker.support import AT, PHONE, metrics, records, sample, stop_after


def runner(job: Job, clock: FakeClock | None = None):
    ops, wm = metrics()
    clock = clock or FakeClock(AT)
    return JobRunner(job, clock, wm, random.Random(5)), clock, ops


async def ok(call: int) -> int:
    return call


async def test_an_interval_job_runs_at_start_then_waits_its_interval_after_each_run_ends():
    stop, started = asyncio.Event(), []
    clock = FakeClock(AT)

    async def body(call: int) -> int:
        started.append(clock.monotonic())
        clock.advance(2)
        return call

    r, _, _ = runner(Job("t.every", stop_after(3, stop, body), Every(60)), clock)
    await r.run(stop)
    assert started[0] == 1000.0
    assert [b - a for a, b in pairwise(started)] == [62.0, 62.0]


async def test_jitter_only_ever_delays_and_stays_within_its_bound():
    stop = asyncio.Event()
    r, clock, _ = runner(Job("t.jitter", stop_after(40, stop, ok), Every(60), jitter=6))
    await r.run(stop)
    first, *rest = clock.sleeps
    assert 0 <= first <= 6
    assert all(60 <= s <= 66 for s in rest)
    assert len(set(rest)) > 1


async def test_a_daily_job_first_runs_at_its_time_and_then_every_day():
    stop, at = asyncio.Event(), []
    clock = FakeClock(AT)

    async def body(call: int) -> int:
        at.append(clock.now())
        return call

    r, _, _ = runner(Job("t.daily", stop_after(3, stop, body), Daily(0, 40)), clock)
    await r.run(stop)
    assert [(t.day, t.hour, t.minute) for t in at] == [(24, 0, 40), (25, 0, 40), (26, 0, 40)]


async def test_a_run_past_its_timeout_fails_and_the_job_keeps_its_schedule(caplog):
    stop = asyncio.Event()

    async def hang(call: int) -> None:
        await asyncio.sleep(10)

    r, clock, ops = runner(Job("t.slow", stop_after(2, stop, hang), Every(60), timeout=0.01))
    await r.run(stop)
    assert clock.sleeps == [0, 60]
    assert sample(ops, "rada_job_runs_total", job="t.slow", result="fail") == 2
    assert {rec.error for rec in records(caplog, "worker.job")} == {"timeout_error"}


async def test_a_transient_failure_is_retried_early_with_backoff_then_the_schedule_resumes():
    stop = asyncio.Event()

    async def flaky(call: int) -> int:
        if call <= 2:
            raise DbBusy("deadlock")
        return call

    r, clock, ops = runner(Job("t.flaky", stop_after(4, stop, flaky), Every(60)))
    await r.run(stop)
    first, b1, b2, after = clock.sleeps
    assert (first, after) == (0, 60)
    assert 0.5 <= b1 <= 1 and 1 <= b2 <= 2
    assert sample(ops, "rada_job_runs_total", job="t.flaky", result="fail") == 2
    assert sample(ops, "rada_job_runs_total", job="t.flaky", result="ok") == 2


async def test_early_retries_stop_at_the_cap_and_wait_for_the_next_run():
    stop = asyncio.Event()

    async def down(call: int) -> None:
        raise DbBusy("deadlock")

    r, clock, _ = runner(Job("t.down", stop_after(6, stop, down), Every(60), retries=2))
    await r.run(stop)
    assert [s >= 60 for s in clock.sleeps] == [False, False, False, True, False, False]


async def test_a_failure_that_is_not_transient_waits_for_the_next_run():
    stop = asyncio.Event()

    async def wrong(call: int) -> None:
        raise Invalid("bad window", code="window_invalid")

    r, clock, _ = runner(Job("t.wrong", stop_after(3, stop, wrong), Every(300)))
    await r.run(stop)
    assert clock.sleeps == [0, 300, 300]


async def test_a_full_batch_is_called_again_at_once_up_to_the_cap():
    stop, calls = asyncio.Event(), []

    async def batch(stop_: asyncio.Event) -> dict[str, int]:
        calls.append(1)
        return {"n": 5000 if len(calls) < 3 else 12}

    job = Job("t.batch", batch, Every(60), repeat_while=lambda r: r["n"] == 5000)
    r, clock, ops = runner(job)
    assert await r.run_once(stop) is None
    assert len(calls) == 3 and clock.sleeps == []
    assert sample(ops, "rada_job_runs_total", job="t.batch", result="ok") == 3

    capped = Job("t.capped", batch, Every(60), repeat_while=lambda r: True, repeat_max=4)
    calls.clear()
    await runner(capped)[0].run_once(stop)
    assert len(calls) == 4


async def test_a_full_batch_is_not_repeated_once_stop_is_set():
    stop, calls = asyncio.Event(), []

    async def batch(stop_: asyncio.Event) -> int:
        calls.append(1)
        stop.set()
        return 1

    await runner(Job("t.batch", batch, Every(60), repeat_while=lambda r: True))[0].run_once(stop)
    assert len(calls) == 1


async def test_a_run_records_its_metrics_and_one_log_line_with_counts(caplog):
    caplog.set_level(logging.INFO, logger="rada.worker.scheduler")

    @dataclass(frozen=True)
    class Run:
        requeued: int
        more: bool

    async def body(stop: asyncio.Event) -> Run:
        return Run(3, False)

    r, clock, ops = runner(Job("t.sweep", body, Every(60)))
    await r.run_once(asyncio.Event())
    (line,) = records(caplog, "worker.job")
    assert (line.job, line.result, line.call, line.counts) == ("t.sweep", "ok", 1, {"requeued": 3, "more": False})
    assert sample(ops, "rada_job_last_success_timestamp_seconds", job="t.sweep") == clock.now().timestamp()
    assert sample(ops, "rada_job_seconds_count", job="t.sweep") == 1


async def test_a_failure_logs_the_code_never_the_message(caplog):
    async def body(stop: asyncio.Event) -> None:
        raise Invalid(f"recipient {PHONE} refused", code="recipient_invalid")

    r, _, ops = runner(Job("t.leak", body, Every(60)))
    error = await r.run_once(asyncio.Event())
    assert isinstance(error, Invalid)
    (line,) = records(caplog, "worker.job")
    assert (line.result, line.error, line.transient) == ("fail", "recipient_invalid", False)
    assert PHONE not in json.dumps(vars(line), default=str)
    assert sample(ops, "rada_job_last_success_timestamp_seconds", job="t.leak") is None


def test_results_become_log_fields():
    @dataclass(frozen=True)
    class Pruned:
        notifications: int
        reservations: int

    assert counts(Pruned(4, 1)) == {"notifications": 4, "reservations": 1}
    assert counts(7) == {"count": 7}
    assert counts({"checked": 4}) == {"checked": 4}
    assert counts(None) == counts(True) == counts([1, 2]) == {}


@pytest.mark.parametrize(
    "kw", [{"timeout": 0}, {"jitter": -1}, {"repeat_max": 0}, {"retries": -1}], ids=lambda kw: next(iter(kw))
)
def test_a_job_with_impossible_settings_fails_when_built(kw):
    with pytest.raises(ValueError, match="job_invalid"):
        Job("t.bad", ok, Every(60), **kw)
