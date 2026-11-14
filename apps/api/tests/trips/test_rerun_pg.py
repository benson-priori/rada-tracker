"""The late-records re-run on the real database: a chunk the tracker buffered is stored behind the live engine's
cursor, ingest queues its day, and the re-run rebuilds the day as if the chunk had come on time. The trip keeps its
id, so the payment on it stays joined, and a second re-run keeps every id. The rebuild rules are pgTAP's
(`db/tests/trips`). The track is set two days back, inside one operating day and the ingest's 60-day window."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from rada.adapters.payments import PaymentMessage
from rada.devices.pg_store import PgDeviceStore
from rada.fleet.lookups import FleetLookups
from rada.fleet.models import Till
from rada.fleet.store import FleetStore
from rada.payments.inbox import PaymentsInbox
from rada.payments.jobs import PaymentsJobs
from rada.trips.engine import run
from rada.trips.engine_store import EngineStore
from rada.trips.positions import Position
from rada.trips.rerun import PgRerun, RerunJob, rerun
from rada.trips.telemetry import PositionReader
from rada.trips.zones import ZoneSet
from tests.fleet.test_fleet_pg import digits
from tests.ops.test_legacy_pg import Fleet, a_fleet
from tests.trips.tracks import Track

AT = (datetime.now(UTC) - timedelta(days=2)).replace(hour=5, minute=0, second=0, microsecond=0)
NOW = timedelta(0)


def slow_run() -> Track:
    return Track(at=AT).dwell(300).drive(east_m=10000, kmh=10).dwell(300)


def record(p: Position) -> dict[str, object]:
    return {
        "time": p.time.isoformat(),
        "priority": 0,
        "lon": p.lon,
        "lat": p.lat,
        "alt": 1660,
        "angle": 90,
        "sats": p.sats,
        "speed": p.speed,
        "event_io": 0,
        "io": {"239": int(bool(p.ignition))},
    }


async def ingest(listener_db, imei: str, positions: list[Position]) -> None:
    store = PgDeviceStore(listener_db)
    for i in range(0, len(positions), 500):
        await store.ingest_batch(imei, "10.0.0.1:1", b"\x00", [record(p) for p in positions[i : i + 500]])


async def live_engine(worker_db, f: Fleet) -> None:
    z = await FleetLookups(worker_db).zone_set_for_engine(f.tenant)
    engine = EngineStore(worker_db)
    state = await engine.state(f.vehicle)
    cursor = state.cursor if state else None
    after = cursor[0] if cursor else AT - timedelta(hours=1)
    positions, _ = await PositionReader(worker_db).since(f.imei, after, limit=5000)
    zones = ZoneSet.from_engine_row(z.version, z.zones)
    batch = run(state.state if state else None, positions, zones, cursor=cursor)
    await engine.apply(f.vehicle, batch)


async def trips_of(admin, f: Fleet) -> list:
    return await admin.fetch(
        "select id, started_at, ended_at, status, start_zone, end_zone, taken_cents from trips.trips"
        " where vehicle_id = $1 order by started_at",
        f.vehicle,
    )


async def paid(api_db, worker_db, till: str, at: datetime) -> str:
    """A till payment at `at`, put through the inbox job."""
    trans = f"TX{digits(8)}"
    inbox = PaymentsInbox(api_db)
    message = PaymentMessage(
        trans_id=trans,
        amount_cents=5000,
        trans_time_utc=at,
        shortcode=till,
        account_ref="",
        msisdn_masked="2547****5678",
        payer_name="TEST PAYER",
        raw={},
        kind="till",
    )
    await inbox.mark_parsed(await inbox.append("daraja_c2b", b'{"TransID": "rerun"}'), message)
    await PaymentsJobs(worker_db).process_inbox(limit=1000)
    return trans


async def test_a_buffered_chunk_stored_late_is_rebuilt_into_its_trip_under_the_same_id(
    api_db, worker_db, listener_db, admin
):
    fleet = await a_fleet(api_db)
    store = FleetStore(api_db)
    await store.vehicle_link_device(fleet.owner, fleet.tenant, fleet.vehicle, fleet.imei)
    till = digits(7)
    await store.vehicle_set_payment_target(fleet.owner, fleet.tenant, fleet.vehicle, Till(till))
    for table in ("vehicle_devices", "vehicle_payment_targets"):
        await admin.execute(
            f"update fleet.{table} set effective_from = $2 where vehicle_id = $1", fleet.vehicle, AT - timedelta(days=1)
        )
    track = slow_run()
    start = AT + timedelta(minutes=15)
    late = [p for p in track.positions if start <= p.time < start + timedelta(minutes=40)]
    await ingest(listener_db, fleet.imei, [p for p in track.positions if p.seq not in {q.seq for q in late}])
    await live_engine(worker_db, fleet)
    [cut] = await trips_of(admin, fleet)
    assert (cut["status"], cut["end_zone"]) == ("short", None)
    trans = await paid(api_db, worker_db, till, cut["started_at"] + timedelta(minutes=2))
    payment = await admin.fetchrow("select state, trip_id, reason from payments.payments where trans_id = $1", trans)
    assert tuple(payment) == ("matched", cut["id"], None)

    await ingest(listener_db, fleet.imei, late)
    reruns = PgRerun(worker_db)
    assert (fleet.vehicle, AT.date(), fleet.tenant) in await reruns.work(1000, NOW)
    done = await rerun(reruns, fleet.vehicle, AT.date())

    [trip] = await trips_of(admin, fleet)
    assert (trip["id"], trip["status"], trip["start_zone"], trip["end_zone"]) == (
        cut["id"],
        "done",
        "Alpha Stage",
        "Bravo Terminus",
    )
    assert (done.trips, done.kept, done.gone, done.applied.written, done.applied.deleted) == (1, 1, 0, 1, 0)
    payment = await admin.fetchrow("select state, trip_id from payments.payments where trans_id = $1", trans)
    assert (payment["state"], payment["trip_id"], trip["taken_cents"]) == ("matched", cut["id"], 5000)
    assert (fleet.vehicle, AT.date(), fleet.tenant) not in await reruns.work(1000, NOW)

    straggler = replace(late[10], time=late[10].time + timedelta(seconds=2))
    await ingest(listener_db, fleet.imei, [straggler])
    again = await rerun(reruns, fleet.vehicle, AT.date())
    assert [r["id"] for r in await trips_of(admin, fleet)] == [cut["id"]]
    assert (again.trips, again.kept, again.gone, again.applied.written) == (1, 1, 0, 1)

    second = replace(late[20], time=late[20].time + timedelta(seconds=2))
    await ingest(listener_db, fleet.imei, [second])
    ran = await RerunJob(reruns, limit=1000, settle=NOW, budget=timedelta(minutes=1)).run_once(asyncio.Event())
    assert ran.rebuilt >= 1
    assert [r["id"] for r in await trips_of(admin, fleet)] == [cut["id"]]
    assert (fleet.vehicle, AT.date(), fleet.tenant) not in await reruns.work(1000, NOW)
