"""Install wrappers against the real procedures: request lifecycle through the owner and staff paths, the
technician list with its uuid[] column, and a visit from scan to live in which every check is judged in Python
from the technician's two reads and accepted by the database's own evidence rule. The job state machine is pgTAP's
(`db/tests/install`)."""

from datetime import UTC, datetime, timedelta
from typing import get_args
from uuid import UUID

import pytest

from rada.core.errors import Conflict, Invalid
from rada.devices.admin import DeviceAdmin
from rada.devices.pg_store import PgDeviceStore
from rada.fleet.store import FleetStore
from rada.install import checks
from rada.install.checks import PhoneFix
from rada.install.models import EVERY_TENANT, Photo, RequestFilter, WindowKind
from rada.install.store import InstallStore
from tests.core.test_db_errors import luhn_imei
from tests.fleet.test_fleet_pg import ALPHA, BOOTSTRAP, digits, owner_and_tenant

WINDOWS: tuple[WindowKind, ...] = get_args(WindowKind)


async def test_request_lifecycle_and_staff_reads(api_db):
    owner, tenant = await owner_and_tenant(api_db)
    install = InstallStore(api_db)
    plate = f"kd{digits(6)}y"

    req = await install.request_create(owner, tenant, plate, f"+2547{digits(8)}", "gate code 4411")
    assert (req.plate, req.status, req.tenant_id, req.vehicle_id) == (plate.upper(), "new", tenant, None)
    with pytest.raises(Conflict) as again:
        await install.request_create(owner, tenant, plate, f"+2547{digits(8)}")
    assert again.value.code == "request_open"

    assert [r.id for r in await install.requests_list(owner, tenant, RequestFilter(status="new"))] == [req.id]
    assert req.id in {r.id for r in await install.requests_list(BOOTSTRAP, None)}
    assert await install.request_cancel(owner, tenant, req.id) is True
    assert await install.request_cancel(owner, tenant, req.id) is False

    techs = await install.technicians_list(BOOTSTRAP)
    assert all(isinstance(t.user_id, UUID) for t in techs)


async def test_a_technician_rewrite_keeps_what_it_states_and_no_fleets_never_means_every_tenant(api_db):
    _, tenant = await owner_and_tenant(api_db)
    user = await api_db.call_value(
        "identity.user_create", BOOTSTRAP, "technician", f"+2547{digits(8)}", None, "Fundi Test", "contractor"
    )
    install = InstallStore(api_db)

    narrow = await install.technician_upsert(BOOTSTRAP, user, "FitCo", fleets_allowed=[tenant], active=False)
    assert (narrow.fleets_allowed, narrow.active) == ([tenant], False)
    renamed = await install.technician_upsert(BOOTSTRAP, user, "FitCo Ltd", fleets_allowed=[tenant], active=False)
    assert (renamed.employer, renamed.fleets_allowed, renamed.active) == ("FitCo Ltd", [tenant], False)
    wide = await install.technician_upsert(BOOTSTRAP, user, "FitCo Ltd", fleets_allowed=EVERY_TENANT, active=True)
    assert (wide.fleets_allowed, wide.active) == (None, True)

    with pytest.raises(Invalid) as empty:
        await install.technician_upsert(BOOTSTRAP, user, "FitCo Ltd", fleets_allowed=[], active=True)
    assert empty.value.code == "fleets_invalid"


def report(at: datetime, ignition: int) -> dict:
    return {
        "time": at.isoformat(),
        "priority": 0,
        "lat": ALPHA[0],
        "lon": ALPHA[1],
        "alt": 1650,
        "angle": 0,
        "sats": 9,
        "speed": 0,
        "event_io": 0,
        "io": {"239": ignition, "66": 27900},
    }


async def assigned_job(api_db, admin):
    """A job scheduled for a technician with a phone, and a stocked unit for it not yet scanned."""
    owner, tenant = await owner_and_tenant(api_db)
    tech = await api_db.call_value(
        "identity.user_create", BOOTSTRAP, "technician", f"+2547{digits(8)}", None, "Fundi Test", "contractor"
    )
    await admin.execute(
        "insert into identity.devices(id, user_id, secret_hash, name, platform)"
        " values (gen_random_uuid(), $1, repeat('c', 64), 'tech phone', 'android')",
        tech,
    )
    install = InstallStore(api_db)
    await install.technician_upsert(BOOTSTRAP, tech, "FitCo", fleets_allowed=[tenant], active=True)
    imei = luhn_imei("35400239" + digits(6))
    await DeviceAdmin(api_db, BOOTSTRAP).add_to_stock(imei, "FMB140")
    plate = f"kd{digits(6)}z"
    req = await install.request_create(owner, tenant, plate, f"+2547{digits(8)}")
    job = await install.job_create(BOOTSTRAP, req.id, tech, datetime.now(UTC) + timedelta(hours=1))
    return install, owner, tenant, tech, job.id, imei, plate


async def scanned_job(api_db, admin):
    install, owner, tenant, tech, job, imei, plate = await assigned_job(api_db, admin)
    await install.job_scan(tech, job, imei)
    return install, owner, tenant, tech, job, imei, plate


async def test_a_visit_goes_live_on_checks_judged_from_the_reads_and_accepted_by_the_database(
    api_db, listener_db, admin
):
    install, owner, tenant, tech, job, imei, plate = await scanned_job(api_db, admin)
    starts = {k: await install.job_check_begin(tech, job, k, restart=False) for k in WINDOWS}
    assert await install.job_check_begin(tech, job, "gps", restart=False) == starts["gps"]

    now = datetime.now(UTC)
    cycle = [report(now - timedelta(seconds=s), ignition) for s, ignition in ((3, 0), (2, 1), (1, 0))]
    await PgDeviceStore(listener_db).ingest_batch(imei, "test", b"", cycle)
    await listener_db.call_value("devices.attest_sim", imei, "89254021" + digits(11))

    status = await install.job_device_status(tech, job)
    assert (status.imei, status.voltage_mv, status.started_at("sim")) == (imei, 27900, starts["sim"])
    positions = await install.job_positions(tech, job)
    assert [p.ignition for p in positions] == [0, 1, 0] and all(p.received_at for p in positions)
    phone = PhoneFix(*ALPHA, accuracy_m=10.0, received_at=status.at)
    outcomes = {k: checks.judge(k, status, positions, phone) for k in WINDOWS}
    assert {k: (o.result, o.reason) for k, o in outcomes.items()} == {
        "power": ("pass", "reporting"),
        "ignition": ("pass", "on_then_off"),
        "gps": ("pass", "near_phone"),
        "sim": ("pass", "attested"),
    }
    for outcome in outcomes.values():
        assert (await install.job_record_check(tech, job, outcome)).result == "pass"

    def photo(kind, digest):
        return Photo(kind, f"jobs/{job}/{kind}.jpg", digest, 123456, "image/jpeg")

    await install.job_photo_record(tech, job, photo("before", "a" * 64))
    with pytest.raises(Conflict) as reused:
        await install.job_photo_record(tech, job, photo("after", "a" * 64))
    assert reused.value.code == "photo_reused"
    await install.job_photo_record(tech, job, photo("after", "b" * 64))
    await FleetStore(api_db).vehicle_create(owner, tenant, plate)
    assert (await install.job_activate(tech, job)).status == "live"
    with pytest.raises(Conflict) as over:
        await install.job_device_status(tech, job)
    assert over.value.code == "job_state"


async def test_a_backlog_flushed_after_the_start_is_refused_by_both_rules(api_db, listener_db, admin):
    install, _, _, tech, job, imei, _ = await scanned_job(api_db, admin)
    await install.job_check_begin(tech, job, "power", restart=False)
    old = datetime.now(UTC) - timedelta(minutes=10)
    await PgDeviceStore(listener_db).ingest_batch(imei, "test", b"", [report(old, 0)])

    out = checks.judge("power", await install.job_device_status(tech, job))
    assert (out.result, out.reason) == ("pending", "clock_behind") and out.value["behind_s"] >= 600
    with pytest.raises(Conflict) as refused:
        await api_db.call_one("install.job_record_check", tech, job, "power", "pass", "{}")
    assert refused.value.code == "check_unproven"
