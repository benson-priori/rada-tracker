"""Live map routes through `create_app` against the published procedures, with a seeded actor in place of the bearer
token: what the map reads for each kind of vehicle, a live trip with its money left out, each gate (wrong fleet, staff,
no fleet, a vehicle scope), and the map style setting that can never carry a key. The flags themselves are pgTAP's
(`db/tests/fleet`)."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from rada.core.settings import Settings
from rada.identity.actor import Actor
from tests.api.test_fleet_routes import added, stock
from tests.api.world import BOOTSTRAP, fleet, member, new_phone, refused, staff, staff_user

PATHS = ("/live/positions", "/live/trips", "/live/map")
MONEY = {"expected_cents", "taken_cents"}


async def tracked(world, admin, tenant, *, at: datetime, speed: int, **latest) -> dict:
    """A vehicle with a tracker on it whose latest fix is `at`."""
    v = await added(world)
    imei = await stock(admin, tenant)
    r = await world.client.put(f"/fleet/vehicles/{v['id']}/tracker", json={"imei": imei})
    assert r.status_code == 200, r.text
    await admin.execute(
        "insert into telemetry.latest(imei, tenant_id, time, received_at, lat, lon, angle, speed, ignition, io,"
        " quarantined) values ($1, $2, $3, $3, -1.2864, 36.8172, 90, $4, $5, $6::jsonb, $7)",
        imei,
        tenant,
        at,
        speed,
        latest.get("ignition"),
        latest.get("io", "{}"),
        latest.get("quarantined", False),
    )
    await admin.execute("update devices.devices set online = $2 where imei = $1", imei, latest.get("online", True))
    return v | {"imei": imei}


async def live_trip(admin, tenant, vehicle: dict, started_at: datetime) -> None:
    await admin.execute(
        "insert into trips.trips(tenant_id, vehicle_id, imei, status, started_at, start_zone, via, distance_m,"
        " duration_s, max_speed, stops, route_key, expected_cents, taken_cents, operating_day)"
        " values ($1, $2, $3, 'live', $4, 'Alpha Stage', '[\"Alpha Stage\"]', 4200, 900, 61, 2, 'alpha-bravo',"
        " 15000, 9000, $5)",
        tenant,
        vehicle["id"],
        vehicle["imei"],
        started_at,
        date(2026, 10, 29),
    )


async def test_the_map_reads_each_vehicle_its_live_trip_and_the_style(world, admin):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    now = datetime.now(UTC)
    moving = await tracked(world, admin, tenant, at=now, speed=3, ignition=1, io='{"240": 1}')
    stale = await tracked(world, admin, tenant, at=now - timedelta(hours=2), speed=40, online=False)
    flagged = await tracked(world, admin, tenant, at=now, speed=0, ignition=0, quarantined=True)
    bare = await added(world)
    await live_trip(admin, tenant, moving, now - timedelta(minutes=15))

    r = await world.client.get("/live/positions")
    assert r.status_code == 200, r.text
    got = {p["vehicle_id"]: p for p in r.json()["items"]}
    assert [p["plate"] for p in r.json()["items"]] == sorted(v["plate"] for v in (moving, stale, flagged, bare))
    flags = ("online", "stale", "quarantined", "moving", "ignition")
    assert tuple(got[moving["id"]][f] for f in flags) == (True, False, False, True, True)
    assert tuple(got[stale["id"]][f] for f in flags) == (False, True, False, False, None)
    assert tuple(got[flagged["id"]][f] for f in flags) == (True, False, True, False, False)
    assert tuple(got[bare["id"]][f] for f in flags) == (False, False, False, False, None)
    assert (got[moving["id"]]["lat"], got[moving["id"]]["angle"], got[moving["id"]]["imei"]) == (
        -1.2864,
        90,
        moving["imei"],
    )
    assert {got[bare["id"]][f] for f in ("imei", "time", "received_at", "lat", "lon", "speed")} == {None}
    assert "tenant_id" not in got[bare["id"]]

    r = await world.client.get("/live/trips")
    assert r.status_code == 200, r.text
    (trip,) = r.json()["items"]
    assert trip == {
        "id": trip["id"],
        "vehicle_id": moving["id"],
        "plate": moving["plate"],
        "started_at": trip["started_at"],
        "start_zone": "Alpha Stage",
        "via": ["Alpha Stage"],
        "distance_m": 4200,
        "duration_s": 900,
        "max_speed": 61,
        "stops": 2,
    }
    assert not MONEY & trip.keys()

    r = await world.client.get("/live/map")
    assert r.status_code == 200 and r.json() == {"style_url": "https://tiles.openfreemap.org/styles/liberty"}, r.text


async def test_a_viewer_sees_the_map_and_a_scoped_manager_only_their_plates(world, admin):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    now = datetime.now(UTC)
    mine = await tracked(world, admin, tenant, at=now, speed=30)
    other = await tracked(world, admin, tenant, at=now, speed=30)
    await live_trip(admin, tenant, mine, now - timedelta(minutes=5))
    await live_trip(admin, tenant, other, now - timedelta(minutes=10))
    manager = await world.users.user_create(BOOTSTRAP, "owner_user", new_phone(), None, "Scoped Manager", None)
    await admin.execute(
        "insert into tenancy.memberships(tenant_id, user_id, role, vehicle_scope) values ($1, $2, 'manager', $3)",
        tenant,
        manager,
        [mine["plate"]],
    )

    world.act_as(member(owner, tenant, "viewer"))
    assert [t["vehicle_id"] for t in (await world.client.get("/live/trips")).json()["items"]] == [
        other["id"],
        mine["id"],
    ]
    world.act_as(member(manager, tenant, "manager"))
    r = await world.client.get("/live/positions")
    assert [p["vehicle_id"] for p in r.json()["items"]] == [mine["id"]], r.text
    r = await world.client.get("/live/trips")
    assert [t["vehicle_id"] for t in r.json()["items"]] == [mine["id"]], r.text


async def test_live_routes_reach_only_the_actors_own_fleet(world):
    owner_a, _ = await fleet(world)
    _, tenant_b = await fleet(world)
    world.act_as(member(owner_a, tenant_b, "owner"))
    for path in ("/live/positions", "/live/trips"):
        refused(await world.client.get(path), 403, "not_a_member")
    r = await world.client.get("/live/map")
    assert r.status_code == 200, "the style is every fleet's and no secret, so only the session's claims gate it"
    world.act_as(staff(await staff_user(world, "support"), "support"))
    for path in PATHS:
        refused(await world.client.get(path), 403, "permission_denied")
    world.act_as(Actor(user_id=owner_a, kind="owner_user", session_id=uuid4()))
    for path in PATHS:
        refused(await world.client.get(path), 403, "permission_denied")
    world.act_as(None)
    for path in PATHS:
        assert (await world.client.get(path)).status_code == 401


@pytest.mark.parametrize(
    "url",
    [
        "https://tiles.example.com/styles/liberty?key=abc",
        "https://tiles.example.com/styles/liberty#key=abc",
        "https://user:pass@tiles.example.com/styles/liberty",
        "http://tiles.example.com/styles/liberty",
        "javascript:alert(1)",
        "https://tiles.example.com/" + "a" * 200,
    ],
)
def test_the_map_style_setting_refuses_anything_that_could_carry_a_key(url):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, map_style_url=url)


def test_the_map_style_setting_takes_a_plain_https_or_local_style():
    for url in ("https://maps.rada.example/styles/rada.json", "http://localhost:8080/styles/dev"):
        assert Settings(_env_file=None, map_style_url=url).map_style_url == url
