"""Fleet wrappers against the real procedures on the throwaway test database: binding, composite unpacking,
null composites, JSON columns and error mapping. The rules themselves are pgTAP's (`db/tests/fleet`)."""

import random
from uuid import UUID

import pytest

from rada.core.errors import Conflict
from rada.fleet.lookups import FleetLookups
from rada.fleet.models import Till, VehicleFilter
from rada.fleet.store import FleetStore
from rada.trips.zones import ZoneSet

BOOTSTRAP = UUID("00000000-0000-4000-8000-000000000001")
ALPHA = (-1.2864, 36.8251)
BRAVO = (-1.3000, 36.7600)


def digits(n: int) -> str:
    return "".join(random.choice("0123456789") for _ in range(n))


async def owner_and_tenant(api_db) -> tuple[UUID, UUID]:
    owner = await api_db.call_value(
        "identity.user_create", BOOTSTRAP, "owner_user", f"+2547{digits(8)}", None, "Fleet Owner", None
    )
    tenant = await api_db.call_one("tenancy.tenant_create", BOOTSTRAP, "owner", "Fleet Test", owner)
    return owner, tenant["id"]


async def test_vehicle_target_and_zones_round_trip(api_db, worker_db):
    owner, tenant = await owner_and_tenant(api_db)
    fleet = FleetStore(api_db)
    plate = f"kd{digits(6)}x"

    v = await fleet.vehicle_create(owner, tenant, plate, "Toyota Hiace")
    assert v.plate == plate.upper() and v.status == "active" and v.current_imei is None
    with pytest.raises(Conflict) as dup:
        await fleet.vehicle_create(owner, tenant, plate)
    assert dup.value.code == "plate_in_use"
    assert [x.id for x in await fleet.vehicles_list(owner, tenant, VehicleFilter(q=plate[:4]))] == [v.id]
    assert (await fleet.vehicle_update(owner, tenant, v.id, seats=14)).seats == 14

    assert await fleet.payment_target_current(owner, tenant, v.id) is None
    till = digits(7)
    target = await fleet.vehicle_set_payment_target(owner, tenant, v.id, Till(till))
    assert (target.kind, target.till, target.effective_to) == ("till", till, None)
    assert await fleet.payment_target_current(owner, tenant, v.id) == target
    assert [t.id for t in await fleet.payment_targets_list(owner, tenant, v.id)] == [target.id]

    await fleet.zone_upsert(owner, tenant, None, "Bravo Terminus", *BRAVO, 150)
    await fleet.zone_upsert(owner, tenant, None, "Alpha Stage", *ALPHA, 100, main=True)
    published = await fleet.zone_set_publish(owner, tenant)
    assert (published.status, published.version, published.zones) == ("published", 1, 2)
    assert (await fleet.zone_set_current(owner, tenant)).id == published.id
    assert [z.name for z in await fleet.zones_list(owner, tenant)] == ["Alpha Stage", "Bravo Terminus"]

    (pos,) = await fleet.latest_positions(owner, tenant)
    assert pos.vehicle_id == v.id and pos.lat is None

    lookups = FleetLookups(worker_db)
    ref = await lookups.vehicle_by_payment_target(till)
    assert (ref.vehicle_id, ref.tenant_id, ref.plate) == (v.id, tenant, v.plate)
    assert await lookups.vehicle_for_imei("352093081452991") is None

    engine = await lookups.zone_set_for_engine(tenant)
    zones = ZoneSet.from_engine_row(engine.version, engine.zones)
    assert zones.version == 1
    assert zones.locate(*ALPHA).name == "Alpha Stage"
    assert zones.locate(*BRAVO).name == "Bravo Terminus"
    assert zones.is_terminus("Alpha Stage") and not zones.is_terminus("Bravo Terminus")
