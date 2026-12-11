"""A late record rebuilds its window: the live engine never sees a position stored behind its cursor, the re-run
does, and the same positions always give the same trips with the same ids."""

import asyncio
import logging
import random
from datetime import timedelta
from uuid import uuid4

import pytest

from rada.core.errors import Conflict, DbUnavailable
from rada.trips import rerun
from rada.trips.engine import cut, run
from rada.trips.engines import V2
from rada.trips.trip import iso, parse_time
from tests.trips.scenarios.cbd import v2, v3
from tests.trips.tracks import ALPHA, MID, T0, Track, zones

VEHICLE = uuid4()
TENANT = uuid4()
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


def as_stored(trip) -> rerun.Stored:
    return rerun.Stored(trip.get("id") or uuid4(), parse_time(trip["started_at"]), parse_time(trip["ended_at"]))


class FakeSide:
    def __init__(self, positions, stored=(), from_at=T0):
        self.all, self.from_at = positions, from_at
        self.stored = list(stored)
        self.applied: list[rerun.Plan] = []
        self.reads: list[tuple] = []

    async def window(self, vehicle, day):
        until = self.all[-1].time + timedelta(seconds=1)
        return rerun.Window(IMEI, day, self.from_at, until, zones(), tuple(self.stored), self.from_at, 1)

    async def positions(self, vehicle, after, until, limit):
        self.reads.append((after, until))
        return [p for p in self.all if after < p.time < until][:limit]

    async def apply(self, vehicle, window, plan, engine_version):
        self.applied.append(plan)
        self.stored = [as_stored(t) for t in plan.trips]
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
    late = {p.seq for p in late_chunk(track)}
    live = closed([p for p in track.positions if p.seq not in late])
    side = FakeSide(track.positions, [as_stored(t) for t in live])
    got = await rerun.rerun(side, VEHICLE, T0.date())
    rebuilt = [{k: v for k, v in t.items() if k != "id"} for t in side.applied[0].trips]
    assert rebuilt == closed(track.positions)
    assert (got.positions, got.trips, got.kept, got.gone) == (len(track.positions), 1, 1, len(live) - 1)
    assert all(
        after >= T0 - rerun.LEAD_IN and until == track.positions[-1].time + timedelta(seconds=1)
        for after, until in side.reads
    )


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


NIGHT = {"overnight_park_s": 4 * 3600.0, "overnight_start_m": 3000.0, "night_arrival": True}


def night_out_and_home() -> Track:
    """A night parked at Mid, a stage that is not a terminus, a run to Bravo and a wait there, then home to Mid."""
    return (
        Track(here=MID)
        .dwell(8 * 3600, step_s=600)
        .drive(east_m=5000)
        .dwell(900, step_s=30)
        .drive(east_m=-5000)
        .dwell(6 * 3600, step_s=600)
    )


def legs(plan: rerun.Plan) -> list[tuple]:
    return [(t["start_zone"], t["end_zone"], t["started_at"], t["ended_at"]) for t in plan.trips]


async def rebuilt_from(from_at, engine) -> list[tuple]:
    side = FakeSide(night_out_and_home().positions, from_at=from_at)
    await rerun.rerun(side, VEHICLE, T0.date(), engine(**NIGHT))
    return legs(side.applied[0])


@pytest.mark.parametrize("engine", [v2, v3], ids=["v2", "v3"])
@pytest.mark.parametrize("starts", ["during the overnight park", "after the run out of it"])
async def test_a_window_starting_after_the_park_began_rebuilds_what_a_replay_of_the_whole_night_gives(engine, starts):
    night = await rebuilt_from(T0 - timedelta(seconds=1), engine)
    assert [leg[:2] for leg in night] == [("Mid", "Bravo Terminus"), ("Bravo Terminus", "Mid")]
    from_at = T0 + timedelta(hours=6) if starts == "during the overnight park" else parse_time(night[0][3])

    assert await rebuilt_from(from_at, engine) == [leg for leg in night if parse_time(leg[2]) > from_at]


async def test_read_from_its_start_alone_a_window_in_the_overnight_park_sees_too_short_a_park(monkeypatch):
    monkeypatch.setattr(rerun, "LEAD_IN", timedelta(0))
    rebuilt = await rebuilt_from(T0 + timedelta(hours=6), v3)
    assert [leg[:2] for leg in rebuilt] == [("Bravo Terminus", None)]


def stored_trip(start_min: float, end_min: float) -> rerun.Stored:
    return rerun.Stored(uuid4(), T0 + timedelta(minutes=start_min), T0 + timedelta(minutes=end_min))


def rebuilt_trip(start_min: float, end_min: float) -> dict:
    return {
        "started_at": iso(T0 + timedelta(minutes=start_min)),
        "ended_at": iso(T0 + timedelta(minutes=end_min)),
        "status": "done",
    }


def kept_ids(plan: rerun.Plan) -> list:
    return [t["id"] for t in plan.trips]


def test_a_rebuilt_trip_whose_start_moved_by_seconds_keeps_the_id_of_the_stored_trip_it_overlaps():
    first, second = stored_trip(5, 65), stored_trip(120, 180)
    plan = rerun.reconcile([second, first], [rebuilt_trip(5.25, 64.5), rebuilt_trip(119.75, 181)])
    assert kept_ids(plan) == [first.id, second.id]
    assert plan.gone == ()


def test_a_stored_trip_split_by_a_late_record_goes_to_the_rebuilt_trip_it_overlaps_most_and_the_other_is_new():
    whole = stored_trip(5, 125)
    plan = rerun.reconcile([whole], [rebuilt_trip(6, 50), rebuilt_trip(55, 125)])
    assert kept_ids(plan) == [None, whole.id]
    assert plan.gone == ()


def test_two_stored_trips_a_late_record_merges_keep_one_id_and_the_lesser_overlap_goes():
    early, late = stored_trip(5, 50), stored_trip(55, 125)
    plan = rerun.reconcile([early, late], [rebuilt_trip(6, 125)])
    assert kept_ids(plan) == [late.id]
    assert plan.gone == (early.id,)


def test_a_rebuilt_trip_starting_when_a_stored_one_did_keeps_its_id_over_a_larger_overlap():
    whole = stored_trip(5, 125)
    plan = rerun.reconcile([whole], [rebuilt_trip(5, 50), rebuilt_trip(55, 125)])
    assert (kept_ids(plan), plan.gone) == ([whole.id, None], ())
    early, late = stored_trip(5, 50), stored_trip(55, 125)
    plan = rerun.reconcile([early, late], [rebuilt_trip(5, 125)])
    assert (kept_ids(plan), plan.gone) == ([early.id], (late.id,))


def test_an_equal_overlap_goes_to_the_stored_trip_that_started_nearer():
    early, late = stored_trip(0, 60), stored_trip(100, 160)
    plan = rerun.reconcile([late, early], [rebuilt_trip(10, 150)])
    assert (kept_ids(plan), plan.gone) == ([early.id], (late.id,))
    early, late = stored_trip(0, 60), stored_trip(70, 130)
    plan = rerun.reconcile([early, late], [rebuilt_trip(50, 80)])
    assert (kept_ids(plan), plan.gone) == ([late.id], (early.id,))


def test_trips_that_only_touch_at_an_end_share_nothing():
    before = stored_trip(0, 60)
    plan = rerun.reconcile([before], [rebuilt_trip(60, 120)])
    assert (kept_ids(plan), plan.gone) == ([None], (before.id,))


def test_stored_trips_no_rebuilt_trip_overlaps_go_in_start_order():
    a, b, c = stored_trip(0, 30), stored_trip(40, 70), stored_trip(200, 230)
    plan = rerun.reconcile([c, b, a], [rebuilt_trip(100, 150)])
    assert (kept_ids(plan), plan.gone) == ([None], (a.id, b.id, c.id))


def random_day(rng: random.Random) -> tuple[list[rerun.Stored], list[dict]]:
    stored, at = [], 0.0
    for _ in range(rng.randint(1, 12)):
        start = at + rng.uniform(1, 30)
        at = start + rng.uniform(5, 60)
        stored.append(stored_trip(start, at))
    shared = rng.sample([s.started_at for s in stored], rng.randint(0, len(stored)))
    starts = sorted({(t - T0) / timedelta(minutes=1) for t in shared} | {rng.uniform(0, at) for _ in range(6)})
    rebuilt = [
        rebuilt_trip(a, a + rng.uniform(0.5, 0.9) * (b - a))
        for a, b in zip(starts, [*starts[1:], at + 30], strict=True)
    ]
    return stored, rebuilt


def test_the_match_does_not_depend_on_the_order_the_stored_trips_come_in():
    rng = random.Random(5)
    for _ in range(50):
        rows, trips = random_day(rng)
        first = rerun.reconcile(rows, trips)
        for _ in range(5):
            rng.shuffle(rows)
            assert rerun.reconcile(rows, trips) == first
        every = [i for i in kept_ids(first) if i is not None] + list(first.gone)
        assert sorted(every) == sorted(s.id for s in rows), "every stored trip is kept once or gone, never both"


def test_no_rebuilt_trip_is_written_onto_the_start_of_another_stored_trip():
    rng = random.Random(7)
    for _ in range(200):
        rows, trips = random_day(rng)
        plan = rerun.reconcile(rows, trips)
        held = {s.started_at: s.id for s in rows}
        for t in plan.trips:
            at = parse_time(t["started_at"])
            assert at not in held or t["id"] == held[at]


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
    """The re-run procedures over one track: every listed day replays it, and a vehicle in `fail` raises instead. A
    vehicle's tenant is `tenants[vehicle]`, else `TENANT`."""

    def __init__(self, listed, fail=None, tenants=None):
        super().__init__(slow_run().positions)
        self.listed = listed
        self.fail = fail or {}
        self.tenants = tenants or {}
        self.set_aside = []

    async def work(self, limit, settle):
        return [(v, day, self.tenants.get(v, TENANT)) for v, day in self.listed[:limit]]

    async def attempt_failed(self, vehicle, day):
        self.set_aside.append(vehicle)

    async def window(self, vehicle, day):
        if vehicle in self.fail:
            raise self.fail[vehicle]
        return await super().window(vehicle, day)


def job(store, limit, engines=None, budget=timedelta(minutes=1)):
    return rerun.RerunJob(store, limit=limit, settle=timedelta(minutes=2), budget=budget, engines=engines)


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


async def test_a_day_over_its_budget_times_out_and_is_sent_to_the_back_and_the_next_day_is_rebuilt_in_the_same_call(
    caplog,
):
    caplog.set_level(logging.INFO, logger="rada.trips.rerun")
    hung, ok = uuid4(), uuid4()
    store = FakeStore([(hung, T0.date()), (ok, T0.date())])
    positions = store.positions

    async def hang_on_the_first_day(vehicle, after, until, limit):
        if vehicle == hung:
            await asyncio.Event().wait()
        return await positions(vehicle, after, until, limit)

    store.positions = hang_on_the_first_day
    async with asyncio.timeout(10):
        got = await job(store, 2, budget=timedelta(milliseconds=50)).run_once(asyncio.Event())
    assert (got.listed, got.rebuilt, got.failed, got.timed_out, got.more) == (2, 1, 0, 1, True)
    assert store.set_aside == [hung]
    assert len(store.applied) == 1
    logged = [
        (r.levelname, r.event, r.vehicle_id, getattr(r, "error", None))
        for r in caplog.records
        if r.name == "rada.trips.rerun"
    ]
    assert logged == [
        ("WARNING", "trips.rerun_failed", str(hung), "rerun_timeout"),
        ("INFO", "trips.rerun_applied", str(ok), None),
    ]


async def test_the_callers_cancel_is_not_taken_for_the_days_budget():
    store = FakeStore([(uuid4(), T0.date())])

    async def hang(*args):
        await asyncio.Event().wait()

    store.positions = hang
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.05):
            await job(store, 1).run_once(asyncio.Event())
    assert store.set_aside == []


def test_a_calls_days_take_at_most_the_batch_at_its_budget():
    assert job(FakeStore([]), 20, budget=timedelta(seconds=30)).longest == 600


def test_a_runs_outcomes_count_each_day_tried_once_keyed_as_the_outcomes():
    run = rerun.RerunRun(10, rebuilt=1, skipped=2, failed=3, timed_out=4, applied=rerun.Applied(written=1), more=True)
    assert run.outcomes == {"rebuilt": 1, "skipped": 2, "failed": 3, "timeout": 4}
    assert tuple(run.outcomes) == rerun.OUTCOMES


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
