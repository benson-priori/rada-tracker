"""`tracker_silent` through the composed worker on this run's own database: the job raises one alert per silence of a
linked tracker, waiting longer for a parked one, and the sender tells the owner by SMS with the plate and the minutes,
never a phone number.

The job reads silence from `devices.devices.last_seen` by the database's clock, so each tracker is placed relative to
the database's `now()`. The SQL cases (`db/tests/alerts/tracker_silent.sql`) cover the gates, the paging and every
other exclusion; these follow the alert through the real job to the SMS."""

import asyncio
import json
from datetime import datetime, timedelta

from rada.adapters.sms.port import segments
from rada.alerts.models import AlertFilter
from rada.alerts.store import AlertsStore
from rada.fleet.store import FleetStore
from tests.core.test_db_errors import luhn_imei
from tests.fleet.test_fleet_pg import digits, owner_and_tenant
from tests.worker.test_failures_pg import Provider, part, passes, until, worker

SILENT = timedelta(hours=3)
BODY = "No position for over 30 minutes."
POWER_LOST_BODY = "The tracker lost power. No position for over 30 minutes."
PARKED_BODY = "No position for over 180 minutes."
SILENT_ONLY = AlertFilter(kind="tracker_silent")


async def tracker(
    admin,
    api_db,
    owner,
    tenant,
    now,
    plate: str,
    *,
    silent=SILENT,
    ignition=1,
    unlinked=False,
    reported=True,
    power_mv=27_500,
) -> tuple:
    """A vehicle with a tracker linked five days ago that last connected `silent` before `now`, its last fix with
    `ignition` (1 running, 0 or None parked) and `power_mv` of outside power. `unlinked` closes the link an hour ago;
    `reported=False` leaves the tracker with a connection but no record."""
    vehicle = await FleetStore(api_db).vehicle_create(owner, tenant, f"ke{digits(6)}{plate}")
    imei = luhn_imei(f"35209309{digits(6)}")
    seen = now - silent
    await admin.execute(
        "insert into devices.devices(imei, model, status, tenant_id, first_seen, last_seen) "
        "values ($1, 'FMB140', 'assigned', $2, $3, $4)",
        imei,
        tenant,
        now - timedelta(days=6),
        seen,
    )
    await admin.execute(
        "insert into fleet.vehicle_devices(tenant_id, vehicle_id, imei, effective_from, effective_to) "
        "values ($1, $2, $3, $4, $5)",
        tenant,
        vehicle.id,
        imei,
        now - timedelta(days=5),
        now - timedelta(hours=1) if unlinked else None,
    )
    if reported:
        await reports(admin, tenant, imei, seen, ignition, power_mv)
    return vehicle, imei


async def reports(
    admin, tenant, imei: str, at: datetime, ignition: int | None = 1, power_mv: int | None = 27_500
) -> None:
    """What the listener leaves behind a record received at `at`: the latest fix and the device's last connection."""
    await admin.execute(
        "insert into telemetry.latest(imei, tenant_id, time, received_at, lat, lon, ignition, io) "
        "values ($1, $2, $3, $4, -1.3, 36.8, $5, $6::jsonb) "
        "on conflict (imei) do update set time = excluded.time, received_at = excluded.received_at, "
        "ignition = excluded.ignition, io = excluded.io",
        imei,
        tenant,
        at - timedelta(minutes=1),
        at,
        ignition,
        json.dumps({} if power_mv is None else {"66": power_mv}),
    )
    await admin.execute("update devices.devices set last_seen = $2 where imei = $1", imei, at)


def seen_at(alert) -> datetime:
    return datetime.fromisoformat(alert.payload["last_seen_at"])


async def test_a_silent_tracker_raises_one_alert_and_the_owner_one_sms_without_a_phone(
    admin, api_db, worker_db, no_quiet_hours
):
    now = await admin.fetchval("select now()")
    owner, tenant = await owner_and_tenant(api_db)
    vehicle, _ = await tracker(admin, api_db, owner, tenant, now, "a")
    provider = Provider()
    sup = worker(worker_db, provider)
    job, store = part(sup, "alerts.job_tracker_silent"), AlertsStore(api_db)

    assert await job.run_once(asyncio.Event()) is None
    [alert] = await store.list_for_tenant(owner, tenant, SILENT_ONLY)
    title = f"{vehicle.plate}: tracker silent"
    assert (alert.vehicle_id, alert.severity, alert.title, alert.body) == (vehicle.id, "warning", title, BODY)
    assert seen_at(alert) == now - SILENT

    assert await job.run_once(asyncio.Event()) is None
    [again] = await store.list_for_tenant(owner, tenant, SILENT_ONLY)
    assert (again.id, again.occurrences) == (alert.id, 1)
    [notice] = await store.notifications_list(owner, tenant)
    assert (notice.alert_id, notice.template) == (alert.id, "alert.tracker_silent")
    key = f"ntf:{notice.id}"

    await until(lambda: provider.calls[key] > 0, passes(part(sup, "sender")))

    [sms] = [s for s in provider.sent if s.idempotency_key == key]
    assert sms.to.startswith("+2547")
    assert sms.body == f"Rada: {title}. {BODY}"
    assert sms.to[-9:] not in sms.body
    assert provider.calls[key] == 1


async def test_an_unlinked_quarantined_or_never_reported_tracker_raises_nothing(admin, api_db, worker_db):
    now = await admin.fetchval("select now()")
    owner, tenant = await owner_and_tenant(api_db)
    silent, _ = await tracker(admin, api_db, owner, tenant, now, "a")
    await tracker(admin, api_db, owner, tenant, now, "b", unlinked=True)
    _, quarantined = await tracker(admin, api_db, owner, tenant, now, "c")
    await admin.execute("update devices.devices set quarantined = true where imei = $1", quarantined)
    await tracker(admin, api_db, owner, tenant, now, "d", reported=False)

    assert await part(worker(worker_db, Provider()), "alerts.job_tracker_silent").run_once(asyncio.Event()) is None

    alerts = await AlertsStore(api_db).list_for_tenant(owner, tenant, SILENT_ONLY)
    assert [a.vehicle_id for a in alerts] == [silent.id]


async def test_a_tracker_that_reports_and_falls_silent_again_raises_a_fresh_alert(admin, api_db, worker_db):
    now = await admin.fetchval("select now()")
    owner, tenant = await owner_and_tenant(api_db)
    vehicle, imei = await tracker(admin, api_db, owner, tenant, now, "a")
    job, store = part(worker(worker_db, Provider()), "alerts.job_tracker_silent"), AlertsStore(api_db)
    assert await job.run_once(asyncio.Event()) is None
    [first] = await store.list_for_tenant(owner, tenant, SILENT_ONLY)

    back = await admin.fetchval("select now()") - timedelta(minutes=40)
    await reports(admin, tenant, imei, back)
    assert await job.run_once(asyncio.Event()) is None

    alerts = await store.list_for_tenant(owner, tenant, SILENT_ONLY)
    assert sorted((seen_at(a), a.id == first.id, a.vehicle_id) for a in alerts) == [
        (now - SILENT, True, vehicle.id),
        (back, False, vehicle.id),
    ]
    assert len(await store.notifications_list(owner, tenant)) == 2


async def test_a_running_tracker_is_silent_after_30_minutes_and_a_parked_one_only_after_3_hours(
    admin, api_db, worker_db
):
    now = await admin.fetchval("select now()")
    owner, tenant = await owner_and_tenant(api_db)
    running, _ = await tracker(admin, api_db, owner, tenant, now, "a", silent=timedelta(minutes=40))
    await tracker(admin, api_db, owner, tenant, now, "b", silent=timedelta(minutes=40), ignition=0)
    await tracker(admin, api_db, owner, tenant, now, "c", silent=timedelta(minutes=40), ignition=None)
    parked, _ = await tracker(admin, api_db, owner, tenant, now, "d", silent=timedelta(hours=4), ignition=0)
    unknown, _ = await tracker(admin, api_db, owner, tenant, now, "e", silent=timedelta(hours=4), ignition=None)

    assert await part(worker(worker_db, Provider()), "alerts.job_tracker_silent").run_once(asyncio.Event()) is None

    alerts = await AlertsStore(api_db).list_for_tenant(owner, tenant, SILENT_ONLY)
    assert {a.vehicle_id: (a.body, a.payload["ignition"]) for a in alerts} == {
        running.id: (BODY, 1),
        parked.id: (PARKED_BODY, 0),
        unknown.id: (PARKED_BODY, None),
    }


async def test_a_tracker_that_lost_power_says_so_in_the_alert_and_in_one_sms_part(
    admin, api_db, worker_db, no_quiet_hours
):
    now = await admin.fetchval("select now()")
    owner, tenant = await owner_and_tenant(api_db)
    cut, _ = await tracker(admin, api_db, owner, tenant, now, "a", power_mv=1_165)
    powered, _ = await tracker(admin, api_db, owner, tenant, now, "b", power_mv=12_300)
    unread, _ = await tracker(admin, api_db, owner, tenant, now, "c", power_mv=None)
    provider = Provider()
    sup = worker(worker_db, provider)
    assert await part(sup, "alerts.job_tracker_silent").run_once(asyncio.Event()) is None

    store = AlertsStore(api_db)
    alerts = {a.vehicle_id: a for a in await store.list_for_tenant(owner, tenant, SILENT_ONLY)}
    assert {v: (a.body, a.reason) for v, a in alerts.items()} == {
        cut.id: (POWER_LOST_BODY, "power_lost"),
        powered.id: (BODY, None),
        unread.id: (BODY, None),
    }
    assert alerts[cut.id].payload["power_mv"] == 1_165

    [notice] = [n for n in await store.notifications_list(owner, tenant) if n.alert_id == alerts[cut.id].id]
    key = f"ntf:{notice.id}"
    await until(lambda: provider.calls[key] > 0, passes(part(sup, "sender")))
    [sms] = [s for s in provider.sent if s.idempotency_key == key]
    assert sms.body == f"Rada: {cut.plate}: tracker silent. {POWER_LOST_BODY}"
    assert segments(sms.body) == 1
