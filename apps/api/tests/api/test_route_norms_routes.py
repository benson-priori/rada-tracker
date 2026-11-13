"""The owner's usual-trip route through `create_app` against the published procedure, with a seeded actor in place of
the bearer token: the bands at or above the active `norm_min_trips`, each ending at the next active start hour, none
for a route with no published band, none for a vehicle-scoped member, each gate (another fleet, staff, no fleet, no
actor) and a refused route key. Which bands publish is pgTAP's (`db/tests/trips/route_norms.sql`)."""

from datetime import UTC, datetime
from uuid import uuid4

from rada.identity.actor import Actor
from tests.api.world import BOOTSTRAP, fleet, invalid, member, new_phone, refused, staff, staff_user

COMPUTED = datetime(2026, 11, 12, 1, tzinfo=UTC)


async def published(admin, tenant, route_key: str, band: int, trips: int, source: str = "odometer") -> None:
    await admin.execute(
        "insert into trips.route_norms(tenant_id, route_key, band, trips, duration_p25_s, duration_p50_s,"
        " duration_p75_s, distance_p25_m, distance_p50_m, distance_p75_m, distance_source, computed_at)"
        " values ($1, $2, $3, $4, 1500, 1800, 2400, 11000, 12000, 13500, $5, $6)",
        tenant,
        route_key,
        band,
        trips,
        source,
        COMPUTED,
    )


def band(start: int, end: int, trips: int, source: str = "odometer") -> dict:
    return {
        "band_start_hour": start,
        "band_end_hour": end,
        "trips": trips,
        "duration_p25_s": 1500,
        "duration_p50_s": 1800,
        "duration_p75_s": 2400,
        "distance_p25_m": 11000,
        "distance_p50_m": 12000,
        "distance_p75_m": 13500,
        "distance_source": source,
        "computed_at": "2026-11-12T01:00:00Z",
    }


async def test_an_owner_reads_a_routes_usual_trip_by_band_without_the_thin_ones(world, admin):
    owner, tenant = await fleet(world)
    await published(admin, tenant, "alpha-bravo", 20, 9, "gps")
    await published(admin, tenant, "alpha-bravo", 5, 12)
    await published(admin, tenant, "alpha-bravo", 10, 4)
    await published(admin, tenant, "bravo-alpha", 16, 30)
    world.act_as(member(owner, tenant, "owner"))

    r = await world.client.get("/routes/alpha-bravo/norms")
    assert r.status_code == 200, r.text
    assert r.json() == {"items": [band(5, 10, 12), band(20, 5, 9, "gps")]}
    assert (await world.client.get("/routes/charlie-delta/norms")).json() == {"items": []}


async def test_route_norms_reach_only_the_actors_own_fleet(world, admin):
    owner_a, tenant_a = await fleet(world)
    owner_b, tenant_b = await fleet(world)
    await published(admin, tenant_a, "alpha-bravo", 5, 12)
    path = "/routes/alpha-bravo/norms"

    world.act_as(member(owner_a, tenant_b, "owner"))
    refused(await world.client.get(path), 403, "not_a_member")
    world.act_as(member(owner_b, tenant_b, "owner"))
    assert (await world.client.get(path)).json() == {"items": []}
    world.act_as(staff(await staff_user(world, "support"), "support"))
    refused(await world.client.get(path), 403, "permission_denied")
    world.act_as(Actor(user_id=owner_a, kind="owner_user", session_id=uuid4()))
    refused(await world.client.get(path), 403, "permission_denied")
    world.act_as(None)
    assert (await world.client.get(path)).status_code == 401


async def test_a_vehicle_scoped_member_reads_no_usual_trip_while_an_unscoped_one_does(world, admin):
    owner, tenant = await fleet(world)
    await published(admin, tenant, "alpha-bravo", 5, 12)
    scoped, unscoped = [
        await world.users.user_create(BOOTSTRAP, "owner_user", new_phone(), None, name, None)
        for name in ("Scoped Viewer", "Fleet Viewer")
    ]
    await admin.execute(
        "insert into tenancy.memberships(tenant_id, user_id, role, vehicle_scope) values ($1, $2, 'viewer', $3),"
        " ($1, $4, 'viewer', null)",
        tenant,
        scoped,
        ["KDK 412B"],
        unscoped,
    )
    path = "/routes/alpha-bravo/norms"

    world.act_as(member(scoped, tenant, "viewer"))
    assert (await world.client.get(path)).json() == {"items": []}
    world.act_as(member(unscoped, tenant, "viewer"))
    assert (await world.client.get(path)).json() == {"items": [band(5, 10, 12)]}


async def test_a_route_key_outside_the_engines_shape_is_refused(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    for key in ("Alpha-Bravo", "alpha_bravo", "a" * 61, "alpha%20bravo"):
        invalid(await world.client.get(f"/routes/{key}/norms"), "path.route_key", "string_pattern_mismatch")
