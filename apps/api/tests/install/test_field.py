"""`FieldChecks` over a store double: what a technician may state, the window kinds judged on the database's clock,
pending never stored, the ignition read paged from before the window, and the phone stamped on arrival."""

from dataclasses import replace
from datetime import datetime, timedelta
from uuid import uuid4

import pytest

from rada.core.errors import Conflict, Invalid
from rada.install.checks import RECORDED_BEFORE, CheckOutcome, TrackerFix
from rada.install.field import PAGE_ROWS, PAGES_MAX, TICK, FieldChecks, PhonePosition
from rada.install.models import JobCheck, JobDeviceStatus, WindowKind
from tests.install.test_checks import NEAR, STAGE, T0, at, ign, status

ACTOR, JOB = uuid4(), uuid4()


class Store:
    def __init__(self, reads: JobDeviceStatus, pages: list[list[TrackerFix]] | None = None):
        self.reads = reads
        self.pages = list(pages or [])
        self.since: list[datetime | None] = []
        self.recorded: list[CheckOutcome] = []

    async def job_check_begin(self, actor, job, kind: WindowKind, *, restart: bool) -> datetime:
        return T0

    async def job_device_status(self, actor, job) -> JobDeviceStatus:
        return self.reads

    async def job_positions(self, actor, job, since=None) -> list[TrackerFix]:
        self.since.append(since)
        return self.pages.pop(0) if self.pages else []

    async def job_record_check(self, actor, job, outcome: CheckOutcome) -> JobCheck:
        self.recorded.append(outcome)
        return JobCheck(uuid4(), job, outcome.kind, outcome.result, outcome.value, self.reads.at, actor)


def field(store: Store) -> FieldChecks:
    return FieldChecks(store)  # type: ignore[arg-type]


async def test_a_by_hand_kind_records_what_was_seen_and_takes_nothing_else():
    store = Store(status())
    run = await field(store).run(ACTOR, JOB, "tamper", result="fail")
    assert (run.outcome.result, run.outcome.reason, run.window) == ("fail", "by_hand", None)
    assert run.check is not None and [o.kind for o in store.recorded] == ["tamper"]
    for stated in ({}, {"result": "pass", "phone": PhonePosition(*STAGE, 10)}):
        with pytest.raises(Invalid) as bad:
            await field(store).run(ACTOR, JOB, "mounting", **stated)
        assert bad.value.code == "check_input_invalid"
    assert len(store.recorded) == 1


@pytest.mark.parametrize(
    ("kind", "stated"),
    [("power", {"result": "pass"}), ("gps", {"result": "pass"}), ("sim", {"phone": PhonePosition(*STAGE, 10)})],
)
async def test_a_window_kind_is_judged_by_the_server_never_stated(kind, stated):
    store = Store(status())
    with pytest.raises(Invalid) as bad:
        await field(store).run(ACTOR, JOB, kind, **stated)
    assert bad.value.code == "check_input_invalid" and store.recorded == []


async def test_a_window_not_begun_is_a_conflict():
    with pytest.raises(Conflict) as early:
        await field(Store(status(power_started_at=None))).run(ACTOR, JOB, "power")
    assert early.value.code == "check_not_begun"


async def test_pending_is_returned_unrecorded_and_a_pass_is_stored_with_its_window():
    store = Store(status(time=None, received_at=None, lat=None, lon=None, sats=None, ignition=None, at=at(30)))
    waiting = await field(store).run(ACTOR, JOB, "power")
    assert (waiting.outcome.result, waiting.check, store.recorded) == ("pending", None, [])
    assert waiting.window is not None and waiting.window.ends_at - waiting.window.started_at == timedelta(minutes=10)

    store.reads = status()
    passed = await field(store).run(ACTOR, JOB, "power")
    assert passed.outcome.result == "pass" and passed.check is not None and len(store.recorded) == 1


async def test_ignition_reads_from_before_the_window_and_pages_while_a_page_is_full():
    full = [TrackerFix(at(-100) + timedelta(milliseconds=i), *NEAR, 8, 0, None, at(1)) for i in range(PAGE_ROWS)]
    store = Store(status(), [full, ign((10, 0), (20, 1), (30, 0))])
    run = await field(store).run(ACTOR, JOB, "ignition")
    assert store.since == [T0 - RECORDED_BEFORE - TICK, full[-1].time]
    assert run.outcome.result == "pass"

    endless = Store(status(), [full] * (PAGES_MAX + 2))
    await field(endless).run(ACTOR, JOB, "ignition")
    assert len(endless.since) == PAGES_MAX


async def test_the_phone_is_stamped_on_the_database_clock_and_a_bad_one_is_refused():
    store = Store(status())
    run = await field(store).run(ACTOR, JOB, "gps", phone=PhonePosition(*STAGE, 12))
    assert (run.outcome.result, run.outcome.reason) == ("pass", "near_phone")
    stale = Store(replace(status(), at=at(200), received_at=at(195), time=at(195), last_seen=at(195)))
    assert (await field(stale).run(ACTOR, JOB, "gps", phone=PhonePosition(*STAGE, 12))).outcome.result == "pass"
    with pytest.raises(Invalid) as bad:
        await field(store).run(ACTOR, JOB, "gps", phone=PhonePosition(*STAGE, 0))
    assert bad.value.code == "phone_fix_invalid"


async def test_begin_returns_the_window_on_the_database_clock():
    window = await field(Store(status())).begin(ACTOR, JOB, "gps", restart=False)
    assert (window.kind, window.started_at, window.ends_at) == ("gps", T0, T0 + timedelta(minutes=5))
