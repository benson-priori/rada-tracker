"""The engine and `trips.engine_apply` together, on the real database: a batch lands whole, a repeat changes
nothing, and an engine that lost its state mid-trip recovers on its next batch instead of being refused."""

from datetime import date, timedelta
from uuid import uuid4

from rada.core.outbox import Outbox
from rada.fleet.store import FleetStore
from rada.trips.engine import run
from rada.trips.engine_store import EngineStore
from rada.trips.events import TRIP_CLOSED
from rada.trips.models import Applied
from rada.trips.store import TripsStore
from rada.trips.trip import parse_time
from tests.events import collect_until
from tests.fleet.test_fleet_pg import digits, owner_and_tenant
from tests.trips.tracks import BRAVO, Track, zones

DAY = date(2026, 10, 20)


async def a_vehicle(api_db):
    owner, tenant = await owner_and_tenant(api_db)
    vehicle = await FleetStore(api_db).vehicle_create(owner, tenant, f"kd{digits(3)}t")
    return owner, tenant, vehicle.id


def closes_of(vehicle):
    return lambda e: e.type == TRIP_CLOSED and e.payload.get("vehicle_id") == str(vehicle)


async def test_an_engine_reset_mid_trip_closes_the_stored_trip_as_stale_and_carries_on(api_db, worker_db):
    owner, tenant, vehicle = await a_vehicle(api_db)
    engine = EngineStore(worker_db)
    box = Outbox(worker_db, f"trips-test-{uuid4().hex[:8]}")

    track = Track().dwell(300).drive(east_m=4000)
    cut = len(track.positions)
    first = run(None, track.positions, zones())
    assert (await engine.apply(vehicle, first)).trips_written == 1
    stored = await engine.state(vehicle)
    assert stored.live_trip["status"] == "live"

    track.drive(east_m=6000).dwell(300).drive(east_m=-3000)
    second = run({"schema": 999}, track.positions[cut:], zones(), cursor=stored.cursor)
    assert second.reset == "unknown_schema"
    assert [t["route_key"] for t in second.trips] == ["bravo-terminus--live"]

    applied = await engine.apply(vehicle, second)
    assert (applied.trips_written, applied.events_written) == (1, 1)

    day = await TripsStore(api_db).list_for_day(owner, tenant, DAY, vehicle)
    by_start = {t.started_at: t for t in day}
    lost, now = sorted(by_start.values(), key=lambda t: t.started_at)
    assert (lost.status, lost.close_reason, lost.stale_close) == ("short", "stale", True)
    assert lost.ended_at == lost.started_at + timedelta(seconds=lost.duration_s)
    assert (now.status, now.start_zone, now.route_key) == ("live", "Bravo Terminus", "bravo-terminus--live")

    [close] = await collect_until(box, closes_of(vehicle), 1)
    assert (close.payload["trip_id"], close.payload["reason"], close.payload["end"]) == (str(lost.id), "stale", None)

    assert await engine.apply(vehicle, second) == Applied(0, 0, applied.cursor_time)
    live = (await engine.state(vehicle)).live_trip
    assert parse_time(live["started_at"]) == parse_time(second.trips[0]["started_at"])


async def test_a_whole_run_lands_once_and_announces_its_close_once(api_db, worker_db):
    _, _, vehicle = await a_vehicle(api_db)
    engine = EngineStore(worker_db)
    box = Outbox(worker_db, f"trips-test-{uuid4().hex[:8]}")

    batch = run(None, Track().dwell(300).drive(east_m=10000).dwell(300).positions, zones())
    assert (await engine.apply(vehicle, batch)).events_written == 1
    assert (await engine.apply(vehicle, batch)).events_written == 0

    [close] = await collect_until(box, closes_of(vehicle), 1)
    assert (close.payload["route_key"], close.payload["reason"]) == ("alpha-stage--bravo-terminus", "arrived")
    assert close.payload["end"] == {"lat": BRAVO[0], "lon": BRAVO[1]}
    assert (await engine.state(vehicle)).cursor == (batch.cursor_time, batch.cursor_seq)
