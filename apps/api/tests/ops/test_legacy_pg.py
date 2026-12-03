"""The legacy import's adapters against the real procedures on the throwaway test database: binding, the counts each
call returns, the trips the bounded replay writes and how refusals map. The rules themselves are pgTAP's
(`db/tests/telemetry/legacy.sql`). The track is synthetic and set ten days back, because the procedures hold it to
the database's own clock and its 60-day window."""

import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from rada.core.errors import Conflict, Forbidden, Invalid
from rada.devices.admin import DeviceAdmin
from rada.devices.pg_store import PgDeviceStore
from rada.fleet.store import FleetStore
from rada.ops import legacy as lg
from rada.ops.legacy_pg import PgLegacy
from rada.trips import history
from rada.trips.engines import V2
from rada.trips.history import PgHistory
from rada.trips.machine import MACHINE_VERSION
from rada.trips.outings import NoiseConfig
from tests.core.test_db_errors import luhn_imei
from tests.fleet.test_fleet_pg import BOOTSTRAP, digits, owner_and_tenant
from tests.ops.test_legacy import line
from tests.trips.tracks import ALPHA, BRAVO, Track


@dataclass(frozen=True)
class Fleet:
    owner: UUID
    tenant: UUID
    vehicle: UUID
    imei: str


@pytest.fixture
async def fleet(api_db) -> Fleet:
    return await a_fleet(api_db)


async def a_fleet(api_db) -> Fleet:
    """An owner's vehicle and an unlinked tracker in its fleet, with Alpha Stage and Bravo Terminus published."""
    owner, tenant = await owner_and_tenant(api_db)
    imei = luhn_imei(f"35209307{random.randint(0, 999999):06d}")
    devices = DeviceAdmin(api_db, BOOTSTRAP)
    await devices.add_to_stock(imei, "FMB140")
    await devices.assign_to_fleet(imei, tenant)
    store = FleetStore(api_db)
    for name, (lat, lon) in (("Alpha Stage", ALPHA), ("Bravo Terminus", BRAVO)):
        await store.zone_upsert(owner, tenant, None, name, lat, lon, 100, main=True)
    await store.zone_set_publish(owner, tenant)
    vehicle = await store.vehicle_create(owner, tenant, f"KD{digits(8)}L")
    return Fleet(owner, tenant, vehicle.id, imei)


def out_and_back(imei: str) -> list[str]:
    at = (datetime.now(UTC) - timedelta(days=10)).replace(hour=6, minute=0, second=0, microsecond=0)
    t = Track(at=at, here=ALPHA, step_s=30).dwell(1800).drive(east_m=10000).dwell(1800).drive(east_m=-10000)
    return [line(imei, p.time, p.lat, p.lon, p.speed, io={"239": 1, "16": 1000}) for p in t.dwell(1800).positions]


def records(lines: list[str]) -> lg.Parsed:
    return lg.parse_all(lines, datetime.now(UTC))


async def imported(legacy: PgLegacy, lines: list[str]) -> lg.Plan:
    parsed = records(lines)
    p = lg.plan(parsed, {imei: await legacy.seam(imei) for imei in parsed.imeis})
    await lg.run_import(p, legacy)
    return p


async def test_an_import_stores_each_record_once_and_a_rerun_stores_nothing_yet_balances(api_db, fleet):
    lines = out_and_back(fleet.imei)
    legacy = PgLegacy(api_db, BOOTSTRAP)

    first = await imported(legacy, lines + lines[:5])
    again = await imported(legacy, lines)

    assert first.balanced and again.balanced and first.unsent == again.unsent == 0
    assert (first.totals().imported, first.totals().duplicates) == (len(lines), 5)
    assert (again.totals().imported, again.totals().duplicates) == (0, len(lines))
    (day,) = lg.check(again, {fleet.imei: await legacy.day_counts(fleet.imei)})
    assert (day.expected, day.legacy, day.native, day.ok, day.driven) == (len(lines), len(lines), 0, True, True)


async def test_records_from_rada_s_first_own_position_on_stay_in_the_file(api_db, listener_db, fleet):
    lines = out_and_back(fleet.imei)
    own = records(lines[100:101]).records[fleet.imei][0]
    await PgDeviceStore(listener_db).ingest_batch(
        fleet.imei, "test:1", b"\x08\x01", [{k: v for k, v in own.as_record().items() if k != "received"}]
    )
    legacy = PgLegacy(api_db, BOOTSTRAP)

    p = await imported(legacy, lines)

    assert p.seams[fleet.imei].rada_first == own.time and p.balanced
    assert (p.totals().imported, p.totals().past_seam) == (100, len(lines) - 100)
    (day,) = lg.check(p, {fleet.imei: await legacy.day_counts(fleet.imei)})
    assert (day.legacy, day.native, day.ok) == (100, 1, True)


async def test_the_open_link_moves_back_once_and_the_replay_writes_history_trips_only(api_db, admin, fleet):
    legacy, side = PgLegacy(api_db, BOOTSTRAP), PgHistory(api_db, BOOTSTRAP)
    start = (await imported(legacy, out_and_back(fleet.imei))).seams[fleet.imei].first_legacy
    await FleetStore(api_db).vehicle_link_device(fleet.owner, fleet.tenant, fleet.vehicle, fleet.imei)

    link = await legacy.backdate_link(fleet.vehicle, fleet.imei, start, None, start)
    with pytest.raises(Conflict) as again:
        await legacy.backdate_link(fleet.vehicle, fleet.imei, start, None, None)
    with pytest.raises(Invalid) as early:
        await legacy.backdate_link(fleet.vehicle, fleet.imei, start - timedelta(seconds=1), None, None)
    live = "select cursor_time, state from trips.engine_states where vehicle_id = $1"
    before = await admin.fetchrow(live, fleet.vehicle)
    config = await side.thresholds()
    out = await history.replay(side, fleet.vehicle, V2(config))
    await history.write(side, fleet.vehicle, out)
    await history.write(side, fleet.vehicle, out)

    assert config == NoiseConfig.from_thresholds(await admin.fetchrow("select * from trips.thresholds_active()"))
    assert out.engine_version == MACHINE_VERSION
    assert isinstance(link, UUID) and (again.value.code, early.value.code) == (
        "already_backdated",
        "from_before_first_legacy",
    )
    assert (await DeviceAdmin(api_db, BOOTSTRAP).device(fleet.imei)).commissioned_at == start
    assert [(t["start_zone"], t["end_zone"], t["status"]) for t in out.trips] == [
        ("Alpha Stage", "Bravo Terminus", "done"),
        ("Bravo Terminus", "Alpha Stage", "done"),
    ]
    rows = await admin.fetch(
        "select trips.is_history(vehicle_id, started_at) as history from trips.trips where vehicle_id = $1",
        fleet.vehicle,
    )
    assert out.written == 4 and [r["history"] for r in rows] == [True, True]
    assert await admin.fetchrow(live, fleet.vehicle) == before


async def test_a_tracker_gone_from_the_vehicle_gets_a_closed_link_over_its_history(api_db, fleet):
    legacy = PgLegacy(api_db, BOOTSTRAP)
    seam = (await imported(legacy, out_and_back(fleet.imei))).seams[fleet.imei]
    end = seam.last_legacy + timedelta(seconds=1)

    link = await legacy.backdate_link(fleet.vehicle, fleet.imei, seam.first_legacy, end, None)
    with pytest.raises(Conflict) as again:
        await legacy.backdate_link(fleet.vehicle, fleet.imei, seam.first_legacy, end, None)
    with pytest.raises(Invalid) as future:
        await legacy.backdate_link(
            fleet.vehicle, fleet.imei, seam.first_legacy, datetime.now(UTC) + timedelta(hours=1), None
        )
    plan = await PgHistory(api_db, BOOTSTRAP).plan(fleet.vehicle)

    assert isinstance(link, UUID) and (again.value.code, future.value.code) == ("already_backdated", "to_invalid")
    assert (plan.imei, plan.from_at, plan.until, plan.zones.version) == (fleet.imei, seam.first_legacy, end, 1)
    assert plan.zones.is_terminus("Alpha Stage") and plan.zones.is_terminus("Bravo Terminus")
    assert (await DeviceAdmin(api_db, BOOTSTRAP).device(fleet.imei)).commissioned_at is None


CALLS = {
    "seam": lambda legacy, side, f: legacy.seam(f.imei),
    "import": lambda legacy, side, f: legacy.import_batch(f.imei, []),
    "day counts": lambda legacy, side, f: legacy.day_counts(f.imei),
    "link": lambda legacy, side, f: legacy.backdate_link(
        f.vehicle, f.imei, datetime.now(UTC) - timedelta(days=1), None, None
    ),
    "plan": lambda legacy, side, f: side.plan(f.vehicle),
    "positions": lambda legacy, side, f: side.positions(f.vehicle, None, 10),
    "apply": lambda legacy, side, f: side.apply(f.vehicle, [], 1),
    "thresholds": lambda legacy, side, f: side.thresholds(),
}


@pytest.mark.parametrize("call", CALLS.values(), ids=CALLS.keys())
@pytest.mark.parametrize("who", ["support", "owner"])
async def test_only_a_super_runs_any_of_it(api_db, fleet, call, who):
    actor = fleet.owner
    if who == "support":
        actor = await api_db.call_value(
            "identity.user_create", BOOTSTRAP, "staff", None, f"support-{digits(8)}@rada.invalid", "Support", "support"
        )

    with pytest.raises(Forbidden) as refused:
        await call(PgLegacy(api_db, actor), PgHistory(api_db, actor), fleet)

    assert refused.value.code == {"support": "permission_denied", "owner": "not_staff"}[who]
