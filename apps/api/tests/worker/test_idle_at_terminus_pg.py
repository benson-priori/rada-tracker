"""The alert-rule jobs through the composed worker on this run's own database, with every threshold read from
`alerts.settings` (staff set them at `/staff/alert-rules`) on each run, never from the worker's own settings, so a
change applies on the next run without a restart. The SQL cases (`db/tests/alerts/idle_at_terminus.sql`,
`rules.sql`) cover every gate; these follow a change through the real jobs and an idle alert to the owner's SMS. The
rules are shared by every test on the database, so each test sets them back."""

import asyncio
from contextlib import asynccontextmanager
from datetime import time, timedelta
from zoneinfo import ZoneInfo

import pytest

from rada.alerts.models import AlertFilter
from rada.alerts.store import AlertsStore
from rada.fleet.store import FleetStore
from tests.api.world import BOOTSTRAP
from tests.fleet.test_fleet_pg import digits, owner_and_tenant
from tests.worker.test_failures_pg import Provider, part, passes, until, worker
from tests.worker.test_tracker_silent_pg import tracker

NAIROBI = ZoneInfo("Africa/Nairobi")
THRESHOLDS = (
    "tracker_silent_minutes",
    "tracker_parked_minutes",
    "tracker_power_lost_volts",
    "idle_factor_pct",
    "idle_min_minutes",
    "idle_min_samples",
    "idle_lookback_days",
    "idle_day_start",
    "idle_day_end",
)
WAITED = timedelta(minutes=45)
ZONES = """
with s as (
    insert into fleet.zone_sets(tenant_id, version, status, published_at)
    select $1, coalesce(max(z.version), 0) + 1, 'published', now() from fleet.zone_sets z where z.tenant_id = $1
    returning id
)
insert into fleet.zones(tenant_id, zone_set_id, name, lat, lon, radius_m, main, kind)
select $1, s.id, 'Kencom', -1.3, 36.8, 150, true, 'terminus' from s
"""
USUAL_WAITS = """
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, start_zone, end_zone, route_key,
                        close_reason, operating_day)
select $1, $2, 'done', d + legs.s, d + legs.e, legs.f, legs.t, 'githurai-kencom', 'arrived', core.operating_day(d)
from (select (((now() at time zone 'Africa/Nairobi')::date - k) + time '12:00') at time zone 'Africa/Nairobi' as d
      from generate_series(1, 3) k) days,
     (values (interval '-1 hour', interval '0', 'Githurai', 'Kencom'),
             (interval '10 minutes', interval '1 hour', 'Kencom', 'Githurai')) legs(s, e, f, t)
"""
ARRIVED = """
insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, start_zone, end_zone, route_key,
                        close_reason, operating_day)
values ($1, $2, 'done', $3::timestamptz - interval '50 minutes', $3, 'Githurai', 'Kencom', 'githurai-kencom',
        'arrived', core.operating_day($3))
"""


@asynccontextmanager
async def rules(api_db, **changes):
    store = AlertsStore(api_db)
    before = await store.rules(BOOTSTRAP)
    kept = {k: getattr(before, k) for k in THRESHOLDS}
    set_ = await store.rules_set(BOOTSTRAP, before.version, kept | changes)
    try:
        yield set_
    finally:
        latest = await store.rules(BOOTSTRAP)
        await store.rules_set(BOOTSTRAP, latest.version, kept)


async def test_the_tracker_silent_job_reads_its_window_from_the_settings_on_every_run(admin, api_db, worker_db):
    now = await admin.fetchval("select now()")
    owner, tenant = await owner_and_tenant(api_db)
    vehicle, _ = await tracker(admin, api_db, owner, tenant, now, "a", silent=WAITED)
    job, store = part(worker(worker_db, Provider()), "alerts.job_tracker_silent"), AlertsStore(api_db)
    silent_only = AlertFilter(kind="tracker_silent")

    async with rules(api_db, tracker_silent_minutes=60):
        assert await job.run_once(asyncio.Event()) is None
        assert await store.list_for_tenant(owner, tenant, silent_only) == []
    async with rules(api_db, tracker_silent_minutes=40):
        assert await job.run_once(asyncio.Event()) is None
        [alert] = await store.list_for_tenant(owner, tenant, silent_only)
    assert (alert.vehicle_id, alert.body) == (vehicle.id, "No position for over 40 minutes.")
    assert alert.since == now - WAITED


async def test_a_vehicle_standing_past_the_usual_wait_raises_one_alert_and_the_owner_one_sms(
    admin, api_db, worker_db, no_quiet_hours
):
    now = await admin.fetchval("select now()")
    if now.astimezone(NAIROBI).time() < time(1):
        pytest.skip("the wait starts before 01:00 Nairobi, before an idle day that starts at midnight")
    owner, tenant = await owner_and_tenant(api_db)
    await admin.execute(ZONES, tenant)
    regular = await FleetStore(api_db).vehicle_create(owner, tenant, f"ke{digits(6)}r")
    await admin.execute(USUAL_WAITS, tenant, regular.id)
    vehicle, _ = await tracker(admin, api_db, owner, tenant, now, "a", silent=timedelta(minutes=1))
    ended = now - WAITED
    await admin.execute(ARRIVED, tenant, vehicle.id, ended)
    provider = Provider()
    sup = worker(worker_db, provider)
    job, store = part(sup, "alerts.job_idle_at_terminus"), AlertsStore(api_db)
    idle_only = AlertFilter(kind="idle_at_terminus")

    async with rules(
        api_db, idle_min_samples=3, idle_min_minutes=40, idle_day_start=time(0), idle_day_end=time(23, 59, 59)
    ):
        assert await job.run_once(asyncio.Event()) is None
        [alert] = await store.list_for_tenant(owner, tenant, idle_only)
        assert await job.run_once(asyncio.Event()) is None
        assert [a.id for a in await store.list_for_tenant(owner, tenant, idle_only)] == [alert.id]

    title = f"{vehicle.plate} idle at Kencom"
    body = f"No trip since {ended.astimezone(NAIROBI):%H:%M}."
    assert (alert.vehicle_id, alert.severity, alert.title, alert.body) == (vehicle.id, "warning", title, body)
    assert (alert.place, alert.since) == ("Kencom", ended)
    assert (alert.payload["usual_minutes"], alert.payload["samples"]) == (10, 3)

    [notice] = await store.notifications_list(owner, tenant)
    assert (notice.alert_id, notice.template) == (alert.id, "alert.idle_at_terminus")
    key = f"ntf:{notice.id}"
    await until(lambda: provider.calls[key] > 0, passes(part(sup, "sender")))
    [sms] = [s for s in provider.sent if s.idempotency_key == key]
    assert sms.body == f"Rada: {title}. {body}"
    assert sms.to[-9:] not in sms.body
