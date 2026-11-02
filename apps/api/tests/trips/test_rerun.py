"""A late record rebuilds its window: the live engine never sees a position stored behind its cursor, the re-run
does, and the same positions always give the same trips with the same ids."""

import asyncio
import logging
from datetime import timedelta
from uuid import uuid4

import pytest

from rada.core.errors import Conflict, DbUnavailable
from rada.trips import rerun
from rada.trips.engine import cut, run
from rada.trips.engines import V2
from rada.trips.trip import parse_time
from tests.trips.tracks import ALPHA, T0, Track, zones

VEHICLE = uuid4()
IMEI = "354002395635202"


def slow_run() -> Track:
    return Track().dwell(300).drive(east_m=10000, kmh=10).dwell(300)


def late_chunk(track: Track):
    """The middle 40 minutes of the drive, which the tracker buffered and sent after the engine had passed it."""
    start = track.positions[0].time + timedelta(minutes=15)
    return [p for p in track.positions if start <= p.time < start + timedelta(minutes=40)]


def closed(positions):
    batch = run(None, positions, zones())
    return [t for t in batch.trips if t["status"] != "live"] + cut(batch.state)


class FakeSide:
    def __init__(self, positions, stored=()):
        self.all = positions
        self.stored = list(stored)
        self.applied: list[rerun.Plan] = []
        self.reads: list[tuple] = []

    async def window(self, vehicle, day):
        until = self.all[-1].time + timedelta(seconds=1)
        return rerun.Window(IMEI, day, T0, until, zones(), tuple(self.stored), T0, 1)

    async def positions(self, vehicle, after, until, limit):
        self.reads.append((after, until))
        return [p for p in self.all if after < p.time < until][:limit]

    async def apply(self, vehicle, window, plan, engine_version):
        self.applied.append(plan)
        self.stored = [rerun.Stored(t["id"] or uuid4(), parse_time(t["started_at"])) for t in plan.trips]
        return rerun.Applied(len(plan.trips), len(plan.gone), 0, 0, 0, 0)


def test_the_live_engine_loses_a_buffered_chunk_that_arrives_behind_its_cursor():
    track = slow_run()
    late = {p.seq for p in late_chunk(track)}
    live = closed([p for p in track.positions if p.seq not in late])
    whole = closed(track.positions)
    assert [(t["start_zone"], t["end_zone"], t["status"]) for t in whole] == [("Alpha Stage", "Bravo Terminus", "done")]
    assert live != whole


async def test_the_rerun_takes_in_the_late_chunk_and_rebuilds_the_day_as_if_it_had_come_on_time():
    track = slow_run()
    side = FakeSide(track.positions, [rerun.Stored(uuid4(), track.positions[60].time)])
    got = await rerun.rerun(side, VEHICLE, T0.date())
    rebuilt = [{k: v for k, v in t.items() if k != "id"} for t in side.applied[0].trips]
    assert rebuilt == closed(track.positions)
    assert (got.positions, got.trips, got.kept, got.gone) == (len(track.positions), 1, 0, 1)
    assert all(after >= T0 and until == track.positions[-1].time + timedelta(seconds=1) for after, until in side.reads)


async def test_version_2_rebuilds_the_windows_excursions_and_leaves_the_one_still_out_to_the_live_engine():
    track = Track(here=ALPHA).dwell(60).drive(east_m=400).drive(east_m=-400).dwell(60).drive(east_m=300)
    side = FakeSide(track.positions)
    await rerun.rerun(side, VEHICLE, T0.date(), V2())
    (plan,) = side.applied
    assert plan.trips == ()
    assert [(x["zone"], x["returned_at"] is None) for x in plan.excursions] == [("Alpha Stage", False)]


async def test_two_reruns_of_one_day_give_identical_trips_and_the_second_keeps_every_id():
    side = FakeSide(slow_run().positions)
    await rerun.rerun(side, VEHICLE, T0.date())
    first_ids = [s.id for s in side.stored]
    again = await rerun.rerun(side, VEHICLE, T0.date())
    first, second = side.applied
    assert [{**t, "id": None} for t in first.trips] == [{**t, "id": None} for t in second.trips]
    assert [t["id"] for t in second.trips] == first_ids
    assert (again.kept, again.gone, second.gone) == (1, 0, ())


def test_a_rebuilt_trip_keeps_the_id_of_the_stored_trip_that_started_when_it_did_and_the_rest_go():
    start = T0 + timedelta(minutes=5)
    same, moved, extra = rerun.Stored(uuid4(), start), rerun.Stored(uuid4(), start + timedelta(hours=2)), uuid4()
    rebuilt = [
        {"started_at": "2026-10-20T05:05:00.000Z", "status": "done"},
        {"started_at": "2026-10-20T07:10:00.000Z", "status": "done"},
    ]
    plan = rerun.reconcile([moved, same, rerun.Stored(extra, start + timedelta(hours=1))], rebuilt)
    assert [t["id"] for t in plan.trips] == [same.id, None]
    assert plan.gone == (extra, moved.id)


async def test_trips_outside_the_window_are_left_alone():
    track = slow_run().gap(3600).dwell(300).drive(east_m=-10000, kmh=40).dwell(300)
    side = FakeSide(track.positions)
    first_return = track.positions[len(slow_run().positions)].time

    async def window(vehicle, day):
        return rerun.Window(IMEI, day, T0, first_return, zones(), (), T0, 1)

    side.window = window
    await rerun.rerun(side, VEHICLE, T0.date())
    assert all(parse_time(t["started_at"]) < first_return for t in side.applied[0].trips)
    assert [t["end_zone"] for t in side.applied[0].trips] == ["Bravo Terminus"]


class FakeStore(FakeSide):
    """The re-run procedures over one track: every listed day replays it, and a vehicle in `fail` raises instead."""

    def __init__(self, listed, fail=None):
        super().__init__(slow_run().positions)
        self.listed = listed
        self.fail = fail or {}
        self.set_aside = []

    async def work(self, limit, settle):
        return self.listed[:limit]

    async def attempt_failed(self, vehicle, day):
        self.set_aside.append(vehicle)

    async def window(self, vehicle, day):
        if vehicle in self.fail:
            raise self.fail[vehicle]
        return await super().window(vehicle, day)


def job(store, limit, engines=None):
    return rerun.RerunJob(store, limit=limit, settle=timedelta(minutes=2), engines=engines)


async def test_the_job_rebuilds_each_listed_day_skips_a_race_and_sends_a_failing_day_to_the_back(caplog):
    caplog.set_level(logging.INFO, logger="rada.trips.rerun")
    ok, raced, broken, odd = uuid4(), uuid4(), uuid4(), uuid4()
    fail = {
        raced: Conflict(code="rerun_stale"),
        broken: Conflict(code="zones_unpublished"),
        odd: Conflict(code="outside_window"),
    }
    store = FakeStore([(v, T0.date()) for v in (ok, raced, broken, odd)], fail)
    got = await job(store, 4).run_once(asyncio.Event())
    assert (got.listed, got.rebuilt, got.skipped, got.failed, got.more) == (4, 1, 1, 2, True)
    assert got.applied == rerun.Applied(written=1)
    assert store.set_aside == [broken, odd]
    logged = [(r.levelname, r.event, r.vehicle_id) for r in caplog.records if r.name == "rada.trips.rerun"]
    assert logged == [
        ("INFO", "trips.rerun_applied", str(ok)),
        ("INFO", "trips.rerun_skipped", str(raced)),
        ("WARNING", "trips.rerun_failed", str(broken)),
        ("ERROR", "trips.rerun_outside_window", str(odd)),
    ]


async def test_the_counts_of_every_rebuilt_day_are_summed():
    store = FakeStore([(uuid4(), T0.date()), (uuid4(), T0.date())])
    got = await job(store, 10).run_once(asyncio.Event())
    assert got.applied == rerun.Applied(written=2)
    assert not got.more


async def test_a_page_is_more_only_when_it_was_full_and_a_day_was_rebuilt():
    a, b = uuid4(), uuid4()
    work = [(a, T0.date()), (b, T0.date())]
    raced = {a: Conflict(code="rerun_stale"), b: Conflict(code="engine_moved")}
    assert not (await job(FakeStore(work, raced), 2).run_once(asyncio.Event())).more
    assert (await job(FakeStore(work, {b: raced[b]}), 2).run_once(asyncio.Event())).more


async def test_an_outage_stops_the_run_and_is_raised_for_the_loop_to_back_off():
    a, b = uuid4(), uuid4()
    store = FakeStore([(a, T0.date()), (b, T0.date())], {a: DbUnavailable()})
    with pytest.raises(DbUnavailable):
        await job(store, 2).run_once(asyncio.Event())
    assert store.applied == []


async def test_the_job_stops_between_days_when_asked():
    stop = asyncio.Event()
    store = FakeStore([(uuid4(), T0.date()), (uuid4(), T0.date())])
    apply = store.apply

    async def apply_then_stop(*args):
        stop.set()
        return await apply(*args)

    store.apply = apply_then_stop
    got = await job(store, 2).run_once(stop)
    assert (got.listed, got.rebuilt, len(store.applied)) == (2, 1, 1)
