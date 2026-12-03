"""Engine version 2 through the engine seam, on the real database: the live engine on the thresholds in force, the
history replay and the late-records re-run each write what the state machine made under version 2, with its close
reasons, odometers and timeline, and a trip written again replaces its timeline instead of doubling it. The
track is set three days back, inside one operating day and the ingest's 60-day window."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from rada.devices.pg_store import PgDeviceStore
from rada.fleet.lookups import FleetLookups
from rada.fleet.store import FleetStore
from rada.trips import history
from rada.trips.engine_store import EngineStore
from rada.trips.engines import V2, TripEngine
from rada.trips.positions import Position
from rada.trips.rerun import PgRerun, rerun
from rada.trips.telemetry import CAN_ODOMETER_IO, IGNITION_IO, PositionReader
from rada.trips.zones import ZoneSet
from tests.fleet.test_fleet_pg import BOOTSTRAP
from tests.ops.test_legacy_pg import Fleet, a_fleet
from tests.trips.tracks import Track

AT = (datetime.now(UTC) - timedelta(days=3)).replace(hour=5, minute=0, second=0, microsecond=0)
ODOMETER_M = 1_000_000
ARRIVED = ["departed Alpha Stage", "arrived Bravo Terminus"]


def a_run() -> list[Position]:
    track = Track(at=AT).dwell(300).drive(east_m=10000, kmh=10).dwell(300)
    return [replace(p, can_odometer_m=ODOMETER_M + 10 * i) for i, p in enumerate(track.positions)]


async def a_fitted_fleet(api_db, admin) -> Fleet:
    fleet = await a_fleet(api_db)
    await FleetStore(api_db).vehicle_link_device(fleet.owner, fleet.tenant, fleet.vehicle, fleet.imei)
    await admin.execute(
        "update fleet.vehicle_devices set effective_from = $2 where vehicle_id = $1",
        fleet.vehicle,
        AT - timedelta(days=1),
    )
    return fleet


async def ingest(listener_db, imei: str, positions: list[Position]) -> None:
    store = PgDeviceStore(listener_db)
    records = [
        {
            "time": p.time.isoformat(),
            "priority": 0,
            "lon": p.lon,
            "lat": p.lat,
            "alt": 1660,
            "angle": 90,
            "sats": p.sats,
            "speed": p.speed,
            "event_io": 0,
            "io": {IGNITION_IO: int(bool(p.ignition)), CAN_ODOMETER_IO: p.can_odometer_m},
        }
        for p in positions
    ]
    for i in range(0, len(records), 500):
        await store.ingest_batch(imei, "10.0.0.1:1", b"\x00", records[i : i + 500])


async def live_pass(worker_db, f: Fleet, engine: TripEngine) -> None:
    z = await FleetLookups(worker_db).zone_set_for_engine(f.tenant)
    store = EngineStore(worker_db)
    state = await store.state(f.vehicle)
    cursor = state.cursor if state else None
    positions, _ = await PositionReader(worker_db).since(
        f.imei, cursor[0] if cursor else AT - timedelta(hours=1), limit=5000
    )
    batch = engine.run(state.state if state else None, positions, ZoneSet.from_engine_row(z.version, z.zones), cursor)
    await store.apply(f.vehicle, batch)


async def written(admin, f: Fleet) -> list:
    return await admin.fetch(
        "select t.id, t.started_at, t.status, t.engine_version, t.close_reason, t.reasons, t.departure_odometer_m,"
        " t.arrival_odometer_m, t.threshold_version,"
        " array(select e.type || ' ' || coalesce(e.zone, '-') from trips.trip_events e"
        " where e.trip_id = t.id order by e.seq) as timeline from trips.trips t where t.vehicle_id = $1"
        " order by t.started_at",
        f.vehicle,
    )


def arrived_under_v2(trip) -> None:
    assert (trip["status"], trip["engine_version"], trip["close_reason"], trip["reasons"]) == ("done", 2, "arrived", [])
    assert ODOMETER_M < trip["departure_odometer_m"] < trip["arrival_odometer_m"]
    assert trip["timeline"] == ARRIVED


async def test_the_live_engine_on_the_thresholds_in_force_writes_version_2_with_its_reasons_odometers_and_timeline(
    api_db, worker_db, listener_db, admin
):
    fleet = await a_fitted_fleet(api_db, admin)
    await ingest(listener_db, fleet.imei, a_run())

    engine = V2(await EngineStore(worker_db).thresholds())
    assert engine.version == 2, "the seeded thresholds row names every setting the state machine reads"
    await live_pass(worker_db, fleet, engine)

    [trip] = await written(admin, fleet)
    arrived_under_v2(trip)
    in_force = await admin.fetchval("select max(version) from trips.engine_thresholds")
    assert in_force is not None and trip["threshold_version"] == in_force, "a trip records its thresholds version"


async def replay_and_write(side: history.PgHistory, f: Fleet) -> history.Replayed:
    out = await history.replay(side, f.vehicle, V2())
    await history.write(side, f.vehicle, out)
    return out


async def test_a_history_replay_under_version_2_writes_its_timeline_once_however_often_it_runs(
    api_db, listener_db, admin
):
    fleet = await a_fitted_fleet(api_db, admin)
    await ingest(listener_db, fleet.imei, a_run())
    await admin.execute(
        "insert into trips.history_spans(vehicle_id, imei, from_at, until) values ($1, $2, $3, $4)",
        fleet.vehicle,
        fleet.imei,
        AT - timedelta(hours=1),
        AT + timedelta(hours=3),
    )
    side = history.PgHistory(api_db, BOOTSTRAP)

    first = await replay_and_write(side, fleet)
    [trip] = await written(admin, fleet)
    again = await replay_and_write(side, fleet)

    assert (first.engine_version, first.written, again.engine_version, again.written) == (2, 1, 2, 1)
    assert await written(admin, fleet) == [trip]
    arrived_under_v2(trip)


async def test_a_late_chunk_re_run_under_version_2_rebuilds_the_trip_it_split_under_the_same_id(
    api_db, worker_db, listener_db, admin
):
    fleet = await a_fitted_fleet(api_db, admin)
    run = a_run()
    start = AT + timedelta(minutes=15)
    late = [p for p in run if start <= p.time < start + timedelta(minutes=40)]
    await ingest(listener_db, fleet.imei, [p for p in run if p not in late])
    await live_pass(worker_db, fleet, V2())
    cut, *_ = await written(admin, fleet)
    assert (cut["engine_version"], cut["close_reason"]) == (2, "gap")

    await ingest(listener_db, fleet.imei, late)
    done = await rerun(PgRerun(worker_db), fleet.vehicle, AT.date(), V2())

    [trip] = await written(admin, fleet)
    assert (trip["id"], done.kept) == (cut["id"], 1)
    arrived_under_v2(trip)
