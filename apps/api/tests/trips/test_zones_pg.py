"""`ZoneSet.locate` is the engine's twin of `fleet.zone_at`, which the live map uses: for any point both must
name the same zone, or the map and the trips disagree about where a vehicle is."""

import random

import asyncpg

from rada.fleet.lookups import FleetLookups
from rada.fleet.store import FleetStore
from rada.trips.zones import ZoneSet
from tests.conftest import _dsn_for
from tests.fleet.test_fleet_pg import owner_and_tenant

TOWN = (-1.2833, 36.8167)
APART = [
    ("Town", *TOWN, 600),
    ("Westlands", -1.2676, 36.8108, 400),
    ("Museum Hill", -1.2740, 36.8140, 350),
    ("Kawangware", -1.2833, 36.7500, 250),
]
SHARED_CENTRE = [("Town", *TOWN, 600), ("Stage", *TOWN, 80)]


def points(zones: list[tuple[str, float, float, int]], n: int) -> list[tuple[float, float]]:
    rng = random.Random(20261023)
    out = [(lat, lon) for _, lat, lon, _ in zones]
    while len(out) < n:
        _, lat, lon, radius = rng.choice(zones)
        reach = radius * 1.3 / 111000.0
        out.append((lat + rng.uniform(-reach, reach), lon + rng.uniform(-reach, reach)))
    return out


async def disagreements(db_ready, api_db, worker_db, zones, pts) -> tuple[int, list]:
    owner, tenant = await owner_and_tenant(api_db)
    fleet = FleetStore(api_db)
    for i, (name, lat, lon, radius) in enumerate(zones):
        await fleet.zone_upsert(owner, tenant, None, name, lat, lon, radius, main=i == 0)
    await fleet.zone_set_publish(owner, tenant)
    engine = await FleetLookups(worker_db).zone_set_for_engine(tenant)
    twin = ZoneSet.from_engine_row(engine.version, engine.zones)

    admin = await asyncpg.connect(_dsn_for("postgres", db_ready))
    try:
        async with admin.transaction():
            await admin.execute("select set_config('app.tenant_id', $1::text, true)", str(tenant))
            rows = await admin.fetch(
                "select fleet.zone_at($1, p.lat, p.lon) as name"
                " from unnest($2::float8[], $3::float8[]) with ordinality p(lat, lon, n) order by p.n",
                tenant,
                [lat for lat, _ in pts],
                [lon for _, lon in pts],
            )
    finally:
        await admin.close()
    python = [z.name if (z := twin.locate(lat, lon)) else None for lat, lon in pts]
    inside = sum(n is not None for n in python)
    return inside, [(pt, py, r["name"]) for pt, py, r in zip(pts, python, rows, strict=True) if py != r["name"]]


async def test_the_engine_and_the_map_name_the_same_zone_for_every_point(db_ready, api_db, worker_db):
    inside, differ = await disagreements(db_ready, api_db, worker_db, APART, points(APART, 600))
    assert inside > 300
    assert differ == []


async def test_zones_sharing_a_centre_give_the_point_to_the_smaller_one_on_both_sides(db_ready, api_db, worker_db):
    inside, differ = await disagreements(db_ready, api_db, worker_db, SHARED_CENTRE, points(SHARED_CENTRE, 200))
    assert inside > 100
    assert differ == []
