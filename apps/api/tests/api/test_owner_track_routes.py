"""The owner app's trip track and fleet status through `create_app` against the published procedures: what each
reads, and that neither reaches past the member's fleet or vehicle scope. Thinning and the status rules are pgTAP's
(`db/tests/trips/track_read.sql`, `db/tests/fleet/vehicle_statuses.sql`) and the pure tests'."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from rada.identity.actor import Actor
from tests.api.test_fleet_routes import added
from tests.api.test_live_routes import tracked
from tests.api.test_trips_routes import AT, driven, scoped_manager
from tests.api.world import fleet, member, refused, staff, staff_user

FIXES = ((5, -1.29, 36.80), (10, -1.30, 36.81), (14, -1.29, 36.82))


async def with_fixes(world, admin, tenant) -> tuple[dict, object]:
    """A tracked vehicle linked since before `AT`, its done trip at `AT`, and fixes inside the trip and around it."""
    v = await tracked(world, admin, tenant, at=datetime.now(UTC), speed=0)
    await admin.execute(
        "update fleet.vehicle_devices set effective_from = $2 where vehicle_id = $1", v["id"], AT - timedelta(days=1)
    )
    trip = await driven(admin, tenant, v, 0)
    rows = [(m, lat, lon, False) for m, lat, lon in FIXES] + [(12, -1.5, 36.9, True), (30, -1.6, 36.9, False)]
    await admin.executemany(
        "insert into telemetry.positions(imei, time, tenant_id, lat, lon, sats, io, io_hash, quarantined)"
        " values ($1, $2, $3, $4, $5, 9, '{}', md5('{}')::uuid, $6)",
        [(v["imei"], AT + timedelta(minutes=m), tenant, lat, lon, q) for m, lat, lon, q in rows],
    )
    return v, trip


async def test_an_owner_reads_a_done_trips_own_fixes_oldest_first_without_the_unverified_or_outside_ones(world, admin):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    _, trip = await with_fixes(world, admin, tenant)

    r = await world.client.get(f"/trips/{trip}/track")
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["trip_id"], body["completeness"], body["fixes_read"], body["fixes_dropped"]) == (
        str(trip),
        "completed",
        3,
        0,
    )
    assert [(p["lat"], p["lon"]) for p in body["points"]] == [(lat, lon) for _, lat, lon in FIXES]
    assert (body["start"], body["end"]) == (body["points"][0], body["points"][-1])
    assert body["ended_at"] is not None


async def test_a_trip_with_no_fixes_reads_an_empty_track(world, admin):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    trip = await driven(admin, tenant, await added(world), 0, status="short", reason="short_turn")

    body = (await world.client.get(f"/trips/{trip}/track")).json()
    assert (body["completeness"], body["points"], body["start"], body["end"], body["fixes_read"]) == (
        "partial",
        [],
        None,
        None,
        0,
    )


async def test_a_track_reaches_no_one_who_may_not_read_the_trip(world, admin):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    mine = await added(world)
    _, theirs = await with_fixes(world, admin, tenant)
    path = f"/trips/{theirs}/track"

    world.act_as(member(await scoped_manager(world, admin, tenant, mine["plate"]), tenant, "manager"))
    refused(await world.client.get(path), 404, "trip_not_found")
    owner_b, tenant_b = await fleet(world)
    world.act_as(member(owner_b, tenant_b, "owner"))
    refused(await world.client.get(path), 404, "trip_not_found")
    refused(await world.client.get(f"/trips/{uuid4()}/track"), 404, "trip_not_found")
    world.act_as(member(owner, tenant_b, "owner"))
    refused(await world.client.get(path), 403, "not_a_member")
    world.act_as(staff(await staff_user(world, "support"), "support"))
    refused(await world.client.get(path), 403, "permission_denied")
    world.act_as(Actor(user_id=owner, kind="owner_user", session_id=uuid4()))
    refused(await world.client.get(path), 403, "permission_denied")
    world.act_as(None)
    assert (await world.client.get(path)).status_code == 401


async def test_the_status_reads_each_vehicle_with_the_counts_and_a_scoped_manager_only_their_plates(world, admin):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    moving = await tracked(world, admin, tenant, at=datetime.now(UTC), speed=30, ignition=1, io='{"240": 1}')
    bare = await added(world)

    r = await world.client.get("/live/status")
    assert r.status_code == 200, r.text
    body = r.json()
    found = {i["vehicle_id"]: i for i in body["items"]}
    assert (found[moving["id"]]["status"], found[moving["id"]]["unknown_reason"]) == ("live", None)
    assert found[moving["id"]]["position"]["speed_kmh"] == 30
    assert found[bare["id"]] | {"vehicle_id": None} == {
        "vehicle_id": None,
        "plate": bare["plate"],
        "status": "unknown",
        "unknown_reason": "no_tracker",
        "position": None,
        "since": None,
        "place_name": None,
    }
    assert body["counts"] == {"live": 1, "stopped": 0, "offline": 0, "unknown": 1}

    world.act_as(member(await scoped_manager(world, admin, tenant, bare["plate"]), tenant, "manager"))
    body = (await world.client.get("/live/status")).json()
    assert ([i["vehicle_id"] for i in body["items"]], body["counts"]["live"]) == ([bare["id"]], 0)


async def test_the_status_reaches_only_the_actors_own_fleet(world, admin):
    owner_a, tenant_a = await fleet(world)
    world.act_as(member(owner_a, tenant_a, "owner"))
    await added(world)
    owner_b, tenant_b = await fleet(world)
    world.act_as(member(owner_b, tenant_b, "owner"))
    assert (await world.client.get("/live/status")).json()["items"] == []
    world.act_as(member(owner_a, tenant_b, "owner"))
    refused(await world.client.get("/live/status"), 403, "not_a_member")
    world.act_as(staff(await staff_user(world, "support"), "support"))
    refused(await world.client.get("/live/status"), 403, "permission_denied")
    world.act_as(None)
    assert (await world.client.get("/live/status")).status_code == 401
