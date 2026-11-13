import asyncio
import inspect
import random
from datetime import UTC, datetime, timedelta, timezone
from uuid import UUID

import pytest

from rada.adapters.clock import FakeClock
from rada.core.settings import Settings
from rada.fleet.jobs import FleetJobs
from rada.fleet.lookups import FleetLookups
from rada.trips.engine_store import EngineStore
from rada.trips.learning_job import LearningRun
from rada.trips.rerun import PgRerun
from rada.worker.jobs import LEARNING_PAGE, LEARNING_REPEATS, learning_more
from rada.worker.learning import LearningSources
from rada.worker.scheduler import JOB_TIMEOUT_S, JobRunner
from tests.contract import RecordingDb
from tests.worker.support import AT, metrics, table

T1, T2 = UUID(int=1), UUID(int=2)
DAY = datetime(2026, 10, 23, tzinfo=UTC)


def tenants(after, limit):
    following = {None: T1, T1: T2}
    return [{"tenant_id": following[after], "zone_set_version": 3}] if after in following else []


async def test_the_pass_learns_one_tenant_a_call_after_the_last_and_ends_on_an_empty_page():
    db = RecordingDb("rada_worker", {"fleet.route_learning_tenants": tenants, "fleet.zone_set_for_engine": None})
    job = table(db)[0]["trips.learn_routes"]
    _, wm = metrics()

    await JobRunner(job, FakeClock(AT), wm, random.Random(0)).run_once(asyncio.Event())

    assert [a for f, a in db.calls if f == "fleet.route_learning_tenants"] == [(None, 1), (T1, 1), (T2, 1)]
    assert [a for f, a in db.calls if f == "fleet.zone_set_for_engine"] == [(T1,), (T2,)]
    assert LEARNING_PAGE == 1 and job.repeat_max == LEARNING_REPEATS


@pytest.mark.parametrize(
    ("now", "more"),
    [
        (DAY.replace(hour=1, minute=59, second=59), True),
        (DAY.replace(hour=2), False),
        (DAY.replace(hour=4, minute=59, tzinfo=timezone(timedelta(hours=3))), True),
        (DAY.replace(hour=5, tzinfo=timezone(timedelta(hours=3))), False),
    ],
)
def test_no_tenant_starts_from_two_in_the_morning_utc(now, more):
    assert learning_more(LearningRun(1, more=True), now) is more
    assert learning_more(LearningRun(1, more=False), now) is False


def test_the_budget_comes_from_settings_and_the_timeout_covers_it_and_the_page_reads():
    job = table(RecordingDb("rada_worker"), Settings(worker_route_learning_budget_seconds=120))[0]["trips.learn_routes"]

    assert inspect.unwrap(job.run).__self__.budget == timedelta(seconds=120)
    assert job.timeout == LEARNING_PAGE * 120 + 2 * JOB_TIMEOUT_S


async def test_each_read_and_the_publish_reach_their_procedure_as_the_worker():
    db = RecordingDb("rada_worker", {"trips.route_learning_trips": [], "trips.rerun_positions": []})
    src = LearningSources(FleetJobs(db), FleetLookups(db), EngineStore(db), PgRerun(db))

    await src.trips(T1, DAY, DAY + timedelta(days=1), None, None, 500)
    await src.positions(T2, DAY, DAY + timedelta(hours=1), 200)
    await src.publish(T1, 3, [])

    assert db.calls == [
        ("trips.route_learning_trips", (T1, DAY, DAY + timedelta(days=1), None, None, 500)),
        ("trips.rerun_positions", (T2, DAY, DAY + timedelta(hours=1), 200)),
        ("fleet.zone_routes_auto_publish", (T1, 3, "[]")),
    ]


async def test_the_norm_settings_trips_and_apply_reach_their_procedure_as_the_worker():
    db = RecordingDb(
        "rada_worker",
        {
            "trips.thresholds_active": {"norm_band_hours": [16, 5], "norm_min_trips": 4, "jump_kmh": 150},
            "trips.route_norm_trips": [],
            "trips.route_norms_apply": 1,
        },
    )
    src = LearningSources(FleetJobs(db), FleetLookups(db), EngineStore(db), PgRerun(db))
    page = (T1, DAY - timedelta(days=28), DAY, None, None, 1000)

    config = await src.norm_config()
    assert await src.norm_trips(*page) == []
    assert await src.norms_apply(T1, [{"route_key": "alpha-bravo", "band": 5}]) == 1

    assert (config.band_hours, config.min_trips, config.max_kmh) == ((5, 16), 4, 150.0)
    assert db.calls == [
        ("trips.thresholds_active", ()),
        ("trips.route_norm_trips", page),
        ("trips.route_norms_apply", (T1, '[{"route_key":"alpha-bravo","band":5}]')),
    ]
