"""The worker end to end on this run's own database (ADR-0034, Tests): a fitted vehicle's positions go in, the
composed engine loop closes the trip, the trip-payment job finds no M-Pesa on it, and the sender loop tells the
owner by SMS through the fake gateway and the durable notice meter.

The job judges trips by the database's clock, so the trip is placed about three hours before the database's `now()`.
Quiet hours are one platform-wide window read at claim time, so this run's database has them off for the test and
restores them after: the outcome never depends on the hour the suite runs."""

import asyncio
import json
from datetime import time, timedelta, timezone
from uuid import uuid4

import pytest

from rada.adapters.clock import FakeClock
from rada.alerts.models import AlertFilter
from rada.alerts.store import AlertsStore
from rada.core.settings import Settings
from rada.fleet.models import Till
from rada.fleet.store import FleetStore
from rada.ops.metrics import Metrics
from rada.payments.inbox import PaymentsInbox
from rada.worker import compose
from tests.alerts.test_sender import metered
from tests.core.test_db_errors import luhn_imei
from tests.fleet.test_fleet_pg import BOOTSTRAP, digits, owner_and_tenant
from tests.trips.tracks import Track, zones
from tests.worker.support import AT, sample
from tests.worker.test_failures_pg import Provider, part, passes, until

NAIROBI = timezone(timedelta(hours=3))


@pytest.fixture
async def no_quiet_hours(admin, api_db):
    start, end = await admin.fetchrow("select quiet_start, quiet_end from alerts.settings")
    store = AlertsStore(api_db)
    await store.quiet_hours_set(BOOTSTRAP, time(0), time(0))
    try:
        yield
    finally:
        await store.quiet_hours_set(BOOTSTRAP, start, end)


async def fitted_vehicle_with_a_till(admin, api_db, since) -> tuple:
    owner, tenant = await owner_and_tenant(api_db)
    fleet = FleetStore(api_db)
    vehicle = await fleet.vehicle_create(owner, tenant, f"ke{digits(3)}w")
    for z in zones().zones:
        await fleet.zone_upsert(owner, tenant, None, z.name, z.lat, z.lon, z.radius_m, main=z.main)
    await fleet.zone_set_publish(owner, tenant)
    await fleet.vehicle_set_payment_target(owner, tenant, vehicle.id, Till(digits(7)))
    await admin.execute(
        "update fleet.vehicle_payment_targets set effective_from = $2 where vehicle_id = $1", vehicle.id, since
    )
    imei = luhn_imei(f"35209308{digits(6)}")
    await admin.execute(
        "insert into devices.devices(imei, model, status, tenant_id) values ($1, 'FMB140', 'assigned', $2)",
        imei,
        tenant,
    )
    await admin.execute(
        "insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from) values ($1, $2, $3, $4)",
        tenant,
        vehicle.id,
        imei,
        since,
    )
    return owner, tenant, vehicle, imei


async def drives(admin, tenant, imei: str, track: Track) -> None:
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


async def test_positions_in_a_closed_trip_with_no_m_pesa_raises_an_alert_and_the_owner_gets_one_sms(
    admin, api_db, worker_db, no_quiet_hours
):
    since = await admin.fetchval("select now()") - timedelta(hours=3)
    owner, tenant, vehicle, imei = await fitted_vehicle_with_a_till(admin, api_db, since)
    await drives(admin, tenant, imei, Track(at=since + timedelta(minutes=1)).dwell(300).drive(east_m=10000).dwell(300))
    await PaymentsInbox(api_db).append("daraja_c2b", json.dumps({"TransID": f"TS{uuid4().hex[:8]}"}).encode())

    ops, provider = Metrics("worker"), Provider()
    sup = compose(
        Settings(worker_name=f"scenario-{uuid4().hex[:8]}"),
        worker_db,
        ops,
        clock=FakeClock(AT),
        gateway=metered(provider, worker_db),
        sources={},
    )
    closed: list = []

    async def engine_pass() -> None:
        await part(sup, "engine").run_once(asyncio.Event())
        closed[:] = await admin.fetch(
            "select id, status, close_reason, ended_at from trips.trips where vehicle_id = $1 and status <> 'live'",
            vehicle.id,
        )

    await until(lambda: bool(closed), engine_pass)
    [trip] = closed
    assert (trip["status"], trip["close_reason"]) == ("done", "arrived")

    assert await part(sup, "alerts.job_trip_payment_alerts").run_once(asyncio.Event()) is None
    [alert] = await AlertsStore(api_db).list_for_tenant(owner, tenant, AlertFilter(vehicle=vehicle.id))
    ended = trip["ended_at"].astimezone(NAIROBI).strftime("%H:%M")
    title = f"{vehicle.plate}: no M-Pesa on the trip that ended at {ended}"
    assert (alert.kind, alert.severity, alert.trip_id, alert.title) == ("no_payment", "warning", trip["id"], title)
    [notice] = await AlertsStore(api_db).notifications_list(owner, tenant)
    key = f"ntf:{notice.id}"

    await until(lambda: provider.calls[key] > 0, passes(part(sup, "sender")))

    [sms] = [s for s in provider.sent if s.idempotency_key == key]
    assert sms.to.startswith("+2547")
    assert sms.body == f"Rada alert: {title}. No fare was paid by M-Pesa on this trip."
    [sent] = await AlertsStore(api_db).notifications_list(owner, tenant)
    assert (sent.status, sent.user_id, sent.alert_id, sent.attempts) == ("sent", owner, alert.id, 1)
    assert provider.calls[key] == 1
    assert sample(ops, "rada_worker_items_total", loop="engine", outcome="applied") >= 1
    assert sample(ops, "rada_worker_items_total", loop="sender", outcome="sent") >= 1
