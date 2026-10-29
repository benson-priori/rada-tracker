import asyncio
import random
from datetime import UTC, datetime, timedelta, timezone

import pytest

from rada.adapters.clock import FakeClock, SystemClock
from rada.adapters.sms import SmsIndeterminate, SmsPermanent, SmsTemporary
from rada.core.errors import Conflict, DbBusy, DbUnavailable, Invalid
from rada.worker.timing import Daily, Every, backoff, pause, transient
from tests.worker.support import AT


def test_a_daily_job_waits_for_todays_time_or_else_tomorrows_in_utc():
    assert Daily(0, 50).next(AT) == 300
    assert Daily(0, 40).next(AT) == 86100
    assert Daily(0, 45).next(AT) == 86400
    nairobi = timezone(timedelta(hours=3))
    assert Daily(0, 30).next(datetime(2026, 10, 23, 3, 0, tzinfo=nairobi)) == 1800
    assert Daily(0, 50).first(AT) == Daily(0, 50).next(AT)


def test_an_interval_job_runs_at_start_then_every_interval():
    assert (Every(60).first(AT), Every(60).next(AT), Every(60).period) == (0, 60, 60)
    assert Daily(1).period == 86400


@pytest.mark.parametrize(
    "build", [lambda: Daily(24), lambda: Daily(0, 60), lambda: Daily(-1), lambda: Every(0), lambda: Every(-5)]
)
def test_impossible_schedules_fail_when_built(build):
    with pytest.raises(ValueError, match="invalid"):
        build()


def test_an_infinite_interval_is_refused():
    with pytest.raises(ValueError, match="interval_invalid"):
        Every(float("inf"))


def test_backoff_doubles_from_one_second_to_the_cap_jittered_in_the_upper_half():
    rng = random.Random(7)
    for failures, ceiling in [(1, 1), (2, 2), (3, 4), (5, 16), (6, 30), (60, 30)]:
        for _ in range(50):
            assert ceiling / 2 <= backoff(failures, rng) <= ceiling
    assert all(backoff(9, rng, cap=5) <= 5 for _ in range(50))


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (DbBusy("deadlock"), True),
        (DbUnavailable("down"), True),
        (SmsTemporary("sms_timeout"), True),
        (SmsIndeterminate("sms_unknown"), False),
        (SmsPermanent("sms_rejected"), False),
        (Invalid("bad", code="limit_invalid"), False),
        (Conflict("taken", code="inbox_state"), False),
        (TimeoutError(), False),
        (RuntimeError("boom"), False),
    ],
)
def test_only_a_database_outage_or_an_adapter_temporary_is_transient(exc, expected):
    assert transient(exc) is expected


async def test_a_pause_ends_at_once_when_stop_is_set():
    stop = asyncio.Event()
    task = asyncio.ensure_future(pause(SystemClock(), 30, stop))
    await asyncio.sleep(0)
    stop.set()
    assert await asyncio.wait_for(task, 1) is True
    assert await pause(SystemClock(), 30, stop) is True


async def test_a_pause_sleeps_on_the_injected_clock():
    clock = FakeClock(datetime(2026, 10, 23, tzinfo=UTC))
    assert await pause(clock, 42, asyncio.Event()) is False
    assert clock.sleeps == [42]
