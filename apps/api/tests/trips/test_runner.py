"""The trip runner: each vehicle on the work list gets one batch from its own device segment, a failing vehicle is
counted, sent to the back and never stops the rest, an outage stops the call, and `more` is true only when a full
page made progress. Offline against the published SQL surface, then once on the real database."""

import asyncio
import json
from collections import Counter
from datetime import timedelta
from uuid import UUID, uuid4

import pytest

from rada.core.errors import Conflict, DbBusy, DbUnavailable, NotFound
from rada.fleet.store import FleetStore
from rada.trips.engine_store import EngineStore
from rada.trips.positions import Position
from rada.trips.runner import APPLIED, BEHIND, EMPTY, FAILED, RESET, TripRunner
from rada.trips.store import TripsStore
from rada.trips.telemetry import PositionReader
from rada.trips.zones import ZoneSet
from tests.contract import RecordingDb
from tests.core.test_db_errors import luhn_imei
from tests.fleet.test_fleet_pg import digits, owner_and_tenant
from tests.trips.tracks import T0, Track, zones

TENANT_A, TENANT_B = uuid4(), uuid4()
V1, V2, V3 = uuid4(), uuid4(), uuid4()
IMEI_1, IMEI_2, IMEI_3 = "352093081452991", "352093081453007", "352093081453015"
BUDGET = timedelta(minutes=1)


def journey() -> list[Position]:
    return Track().dwell(300).drive(east_m=10000).dwell(300).positions


def rows_of(imei: str, positions: list[Position]) -> list[dict]:
    return [
        {
            "seq": p.seq,
            "imei": imei,
            "time": p.time,
            "received_at": p.time,
            "lat": p.lat,
            "lon": p.lon,
            "alt": 1650,
            "angle": 0,
            "sats": p.sats,
            "speed": p.speed,
            "priority": 0,
            "event_io": 0,
            "io": json.dumps({} if p.ignition is None else {"239": int(p.ignition)}),
            "quarantined": p.quarantined,
        }
        for p in positions
    ]


def work(vehicle: UUID, tenant: UUID, imei: str, until=None) -> dict:
    return {
        "vehicle_id": vehicle,
        "tenant_id": tenant,
        "imei": imei,
        "after": T0 - timedelta(seconds=1),
        "until": until,
    }


class Fake:
    """The worker's database as the runner sees it, with every call checked against the published contract."""

    def __init__(self, listed: list[dict], positions: dict[str, list[dict]], states: dict | None = None, apply=None):
        self.lookups: Counter[UUID] = Counter()
        script = {
            "trips.engine_work_list": lambda limit: listed[:limit],
            "trips.engine_state_get": lambda vehicle: (states or {}).get(vehicle, []),
            "telemetry.positions_since": lambda imei, after, limit: [
                r for r in positions.get(imei, []) if r["time"] > after
            ][:limit],
        }
        if apply is not None:
            script["trips.engine_apply"] = apply
        self.db = RecordingDb("rada_worker", script)

    async def zones(self, tenant: UUID) -> ZoneSet:
        self.lookups[tenant] += 1
        return zones()

    def runner(self, page: int = 500, budget: timedelta = BUDGET) -> TripRunner:
        return TripRunner(EngineStore(self.db), PositionReader(self.db), self.zones, budget=budget, page=page)

    def applied_to(self) -> list[UUID]:
        return [args[0] for fn, args in self.db.calls if fn == "trips.engine_apply"]

    def set_aside(self) -> list[UUID]:
        return [args[0] for fn, args in self.db.calls if fn == "trips.engine_attempt_failed"]


class Hangs:
    """A position read that never answers for one device, as one stuck behind a lock would."""

    def __init__(self, reader: PositionReader, imei: str):
        self.reader, self.imei = reader, imei

    async def since(self, imei: str, after, **kw):
        if imei == self.imei:
            await asyncio.Event().wait()
        return await self.reader.since(imei, after, **kw)


def logged(caplog, event):
    return [r for r in caplog.records if getattr(r, "event", None) == event]


async def test_each_vehicle_with_work_gets_one_batch_and_each_tenants_zones_are_read_once():
    listed = [work(V1, TENANT_A, IMEI_1), work(V2, TENANT_A, IMEI_2), work(V3, TENANT_B, IMEI_3)]
    rows = {imei: rows_of(imei, journey()) for imei in (IMEI_1, IMEI_2, IMEI_3)}
    fake = Fake(listed, rows)

    run = await fake.runner().run_once(limit=10, concurrency=2, stop=asyncio.Event())

    assert (run.looked, run.outcomes, run.more) == (3, {APPLIED: 3}, False)
    assert sorted(fake.applied_to()) == sorted([V1, V2, V3])
    assert fake.lookups == {TENANT_A: 1, TENANT_B: 1}
    assert [args[0] for fn, args in fake.db.calls if fn == "telemetry.positions_since"].count(IMEI_1) == 1


async def test_a_segment_that_ended_feeds_only_its_own_rows_to_the_vehicle():
    positions = journey()
    until = positions[40].time
    fake = Fake([work(V1, TENANT_A, IMEI_1, until)], {IMEI_1: rows_of(IMEI_1, positions)})

    await fake.runner().run_once(limit=10, concurrency=1, stop=asyncio.Event())

    _, state, cursor_time, cursor_seq, *_ = fake.db.args_of("trips.engine_apply")
    assert (cursor_time, cursor_seq) == (positions[39].time, positions[39].seq)


async def test_the_read_starts_at_the_vehicles_cursor_when_another_worker_moved_it_since_the_list():
    positions = journey()
    cursor = positions[10]
    state = {
        "state": json.dumps({}),
        "cursor_time": cursor.time,
        "cursor_seq": cursor.seq,
        "engine_version": 1,
        "live_trip": None,
    }
    fake = Fake([work(V1, TENANT_A, IMEI_1)], {IMEI_1: rows_of(IMEI_1, positions)}, {V1: [state]})

    await fake.runner().run_once(limit=10, concurrency=1, stop=asyncio.Event())

    assert fake.db.args_of("telemetry.positions_since") == (IMEI_1, cursor.time, 500)


async def test_a_failing_vehicle_is_counted_set_aside_and_the_others_are_still_served(caplog):
    listed = [work(V1, TENANT_A, IMEI_1), work(V2, TENANT_A, IMEI_2)]
    rows = {IMEI_1: rows_of(IMEI_1, journey())}
    rows[IMEI_2] = [{**r, "io": "{not json"} for r in rows_of(IMEI_2, journey())]
    fake = Fake(listed, rows)

    run = await fake.runner().run_once(limit=2, concurrency=2, stop=asyncio.Event())

    assert run.outcomes == {APPLIED: 1, FAILED: 1}
    assert (fake.applied_to(), fake.set_aside()) == ([V1], [V2])
    assert run.more, "a full page that made progress asks to be called again at once"
    (failed,) = logged(caplog, "trips.engine_failed")
    assert failed.vehicle_id == str(V2)
    assert failed.exc_info, "an unexpected error keeps its traceback"


async def test_a_vehicle_over_its_budget_is_failed_and_set_aside_and_the_next_is_served_in_the_same_call(caplog):
    fake = Fake(
        [work(V1, TENANT_A, IMEI_1), work(V2, TENANT_A, IMEI_2)],
        {imei: rows_of(imei, journey()) for imei in (IMEI_1, IMEI_2)},
    )
    runner = fake.runner(budget=timedelta(milliseconds=50))
    runner.positions = Hangs(runner.positions, IMEI_1)

    async with asyncio.timeout(5):
        run = await runner.run_once(limit=2, concurrency=1, stop=asyncio.Event())

    assert run.outcomes == {FAILED: 1, APPLIED: 1}
    assert (fake.set_aside(), fake.applied_to()) == ([V1], [V2])
    (failed,) = logged(caplog, "trips.engine_failed")
    assert (failed.vehicle_id, failed.error) == (str(V1), "vehicle_budget_exceeded")
    assert not failed.exc_info, "a vehicle over its budget is logged by its code alone"


async def test_the_calls_own_cancel_is_not_taken_for_a_vehicles_budget():
    fake = Fake([work(V1, TENANT_A, IMEI_1)], {IMEI_1: rows_of(IMEI_1, journey())})
    runner = fake.runner()
    runner.positions = Hangs(runner.positions, IMEI_1)

    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.05):
            await runner.run_once(limit=1, concurrency=1, stop=asyncio.Event())

    assert fake.set_aside() == []


async def test_a_full_page_where_nothing_advanced_is_not_more_so_failures_cannot_keep_the_loop_hot():
    listed = [work(V1, TENANT_A, IMEI_1), work(V2, TENANT_A, IMEI_2)]
    rows = {imei: [{**r, "io": "{not json"} for r in rows_of(imei, journey())] for imei in (IMEI_1, IMEI_2)}

    run = await Fake(listed, rows).runner().run_once(limit=2, concurrency=2, stop=asyncio.Event())

    assert (run.outcomes, run.more) == ({FAILED: 2}, False)


async def test_vehicles_that_fail_every_time_go_to_the_back_and_cannot_starve_a_healthy_one():
    broken = [{**r, "io": "{not json"} for r in rows_of(IMEI_1, journey())]
    rows = {IMEI_1: broken, IMEI_2: [{**r, "imei": IMEI_2} for r in broken], IMEI_3: rows_of(IMEI_3, journey())}
    queue = [work(V1, TENANT_A, IMEI_1), work(V2, TENANT_A, IMEI_2), work(V3, TENANT_B, IMEI_3)]

    def to_back(vehicle, *_):
        queue.append(queue.pop(next(i for i, w in enumerate(queue) if w["vehicle_id"] == vehicle)))

    def applied(vehicle, *_):
        to_back(vehicle)
        return {"trips_written": 1, "events_written": 0, "cursor_time": None}

    fake = Fake(queue, rows, apply=applied)
    fake.db.script["trips.engine_attempt_failed"] = to_back
    runner = fake.runner()

    for _ in range(2):
        await runner.run_once(limit=2, concurrency=1, stop=asyncio.Event())

    assert (fake.applied_to(), fake.set_aside()) == ([V3], [V1, V2, V1])


@pytest.mark.parametrize(
    "error",
    [DbBusy("deadlock", detail={"sqlstate": "40P01"}), DbUnavailable("timeout", detail={"sqlstate": "57014"})],
)
async def test_a_deadlock_or_a_statement_timeout_is_the_vehicles_own_failure(error, caplog):
    def refused(*_):
        raise error

    fake = Fake([work(V1, TENANT_A, IMEI_1)], {IMEI_1: rows_of(IMEI_1, journey())}, apply=refused)

    run = await fake.runner().run_once(limit=10, concurrency=1, stop=asyncio.Event())

    assert (run.outcomes, fake.set_aside()) == ({FAILED: 1}, [V1])
    (failed,) = logged(caplog, "trips.engine_failed")
    assert not failed.exc_info, "a known refusal is logged by its code alone"


async def test_an_outage_stops_the_call_and_cancels_the_other_batches_instead_of_failing_each_vehicle():
    b_waiting, cancelled = asyncio.Event(), []

    async def zones_for(tenant: UUID) -> ZoneSet:
        if tenant == TENANT_B:
            b_waiting.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancelled.append(tenant)
                raise
        await b_waiting.wait()
        return zones()

    def down(*_):
        raise DbUnavailable("connection lost", detail={"sqlstate": "08006"})

    fake = Fake([work(V1, TENANT_A, IMEI_1), work(V3, TENANT_B, IMEI_3)], {IMEI_1: rows_of(IMEI_1, journey())})
    fake.db.script["trips.engine_state_get"] = down
    runner = TripRunner(EngineStore(fake.db), PositionReader(fake.db), zones_for, budget=BUDGET)

    with pytest.raises(DbUnavailable):
        await runner.run_once(limit=10, concurrency=2, stop=asyncio.Event())

    assert (cancelled, fake.set_aside()) == ([TENANT_B], [])


async def test_a_vehicle_that_cannot_be_set_aside_is_still_only_its_own_failure(caplog):
    listed = [work(V1, TENANT_A, IMEI_1), work(V2, TENANT_A, IMEI_2)]
    rows = {IMEI_1: [{**r, "io": "{not json"} for r in rows_of(IMEI_1, journey())], IMEI_2: rows_of(IMEI_2, journey())}
    fake = Fake(listed, rows)

    def gone(*_):
        raise NotFound("no such vehicle", code="vehicle_not_found")

    fake.db.script["trips.engine_attempt_failed"] = gone

    run = await fake.runner().run_once(limit=10, concurrency=1, stop=asyncio.Event())

    assert (run.outcomes, fake.applied_to()) == ({FAILED: 1, APPLIED: 1}, [V2])
    (unset,) = logged(caplog, "trips.engine_set_aside_failed")
    assert (unset.vehicle_id, unset.error) == (str(V1), "vehicle_not_found")


async def test_a_batch_another_worker_already_wrote_is_counted_as_behind():
    def refused(*_):
        raise Conflict("cursor", "cursor_backwards")

    fake = Fake([work(V1, TENANT_A, IMEI_1)], {IMEI_1: rows_of(IMEI_1, journey())}, apply=refused)

    run = await fake.runner().run_once(limit=10, concurrency=1, stop=asyncio.Event())

    assert run.outcomes == {BEHIND: 1}


async def test_a_vehicle_whose_rows_were_consumed_meanwhile_writes_nothing():
    fake = Fake([work(V1, TENANT_A, IMEI_1)], {IMEI_1: []})

    run = await fake.runner().run_once(limit=10, concurrency=1, stop=asyncio.Event())

    assert (run.outcomes, fake.applied_to()) == ({EMPTY: 1}, [])


async def test_an_unreadable_state_is_reset_written_and_reported(caplog):
    state = {
        "state": json.dumps({"schema": 999}),
        "cursor_time": None,
        "cursor_seq": None,
        "engine_version": 1,
        "live_trip": None,
    }
    fake = Fake([work(V1, TENANT_A, IMEI_1)], {IMEI_1: rows_of(IMEI_1, journey())}, {V1: [state]})

    run = await fake.runner().run_once(limit=10, concurrency=1, stop=asyncio.Event())

    assert (run.outcomes, fake.applied_to()) == ({RESET: 1}, [V1])
    (reset,) = logged(caplog, "trips.engine_state_reset")
    assert reset.vehicle_id == str(V1)


async def test_a_stop_ends_the_call_before_the_next_vehicle():
    stop = asyncio.Event()
    stop.set()
    fake = Fake([work(V1, TENANT_A, IMEI_1)], {IMEI_1: rows_of(IMEI_1, journey())})

    run = await fake.runner().run_once(limit=1, concurrency=1, stop=stop)

    assert (run.looked, run.more, fake.applied_to()) == (0, False, [])


async def test_the_runner_turns_a_fitted_vehicles_positions_into_trips_and_then_rests(admin, api_db, worker_db):
    owner, tenant = await owner_and_tenant(api_db)
    vehicle = (await FleetStore(api_db).vehicle_create(owner, tenant, f"kr{digits(3)}t")).id
    imei = luhn_imei(f"35209308{digits(6)}")
    start = T0 - timedelta(days=1)
    await admin.execute(
        "insert into devices.devices(imei, model, status, tenant_id) values ($1, 'FMB140', 'assigned', $2)",
        imei,
        tenant,
    )
    await admin.execute(
        "insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from) values ($1, $2, $3, $4)",
        tenant,
        vehicle,
        imei,
        start,
    )
    track = Track(at=start + timedelta(minutes=1)).dwell(300).drive(east_m=10000).dwell(300)
    await admin.executemany(
        "insert into telemetry.positions(imei, time, tenant_id, lat, lon, speed, sats, io, io_hash) "
        "values ($1, $2, $3, $4, $5, $6, $7, $8::jsonb, md5($8::text)::uuid)",
        [
            (imei, p.time, tenant, p.lat, p.lon, p.speed, p.sats, json.dumps({"239": int(bool(p.ignition))}))
            for p in track.positions
        ],
    )
    last = track.positions[-1]
    await admin.execute(
        "insert into telemetry.latest(imei, tenant_id, time, received_at, lat, lon) values ($1, $2, $3, $3, $4, $5)",
        imei,
        tenant,
        last.time,
        last.lat,
        last.lon,
    )
    store = EngineStore(worker_db)
    runner = TripRunner(store, PositionReader(worker_db), lambda _: asyncio.sleep(0, zones()), budget=BUDGET, page=5000)

    assert vehicle in {w.vehicle_id for w in await store.work_list(1000)}
    await runner.run_once(limit=1000, concurrency=4, stop=asyncio.Event())

    state = await store.state(vehicle)
    assert state.cursor_time == last.time
    trips = await TripsStore(api_db).list_for_day(owner, tenant, start.date(), vehicle)
    assert [(t.status, t.start_zone) for t in trips] == [("done", "Alpha Stage")]
    assert vehicle not in {w.vehicle_id for w in await store.work_list(1000)}, "nothing new: the vehicle rests"
