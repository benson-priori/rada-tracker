"""The rules preview routes through `create_app` against the published procedures, with a seeded actor in place of the
bearer token: the newest preview with each vehicle's days counted on both sides, one vehicle's day side by side, each
gate (another fleet, staff, no fleet, no actor), a vehicle scope, each refused input, and that the routes only read.
Which rows a member sees is pgTAP's (`db/tests/trips/rules_preview.sql`)."""

import json
from datetime import timedelta
from uuid import uuid4

from rada.identity.actor import Actor
from tests.api.test_fleet_routes import added
from tests.api.test_trips_routes import AT, DAY, driven, scoped_manager
from tests.api.world import fleet, invalid, member, refused, staff, staff_user

FROM = AT.replace(hour=0) - timedelta(days=6)
UNTIL = AT.replace(hour=0) + timedelta(days=1)
PREVIEW = "/trips/rules-preview"


def replayed(
    side: str, vehicle: dict, hour: int, minutes: int, end_zone: str | None, status: str, reason: str, m: int
) -> dict:
    started = AT + timedelta(hours=hour)
    return {
        "side": side,
        "vehicle_id": vehicle["id"],
        "started_at": started.isoformat(),
        "ended_at": (started + timedelta(minutes=minutes)).isoformat(),
        "start_zone": "Alpha Stage",
        "end_zone": end_zone,
        "status": status,
        "close_reason": reason,
        "distance_m": m,
    }


async def previewed(admin, tenant, vehicles: list[dict], trips: list[dict]) -> str:
    found = await admin.fetchval(
        "select trips.rules_preview_save($1, $2, $3, 18, 2, 1, 1, 3, $4, $5::jsonb)",
        tenant,
        FROM,
        UNTIL,
        [v["id"] for v in vehicles],
        json.dumps(trips),
    )
    return str(found)


async def seeded(world, admin) -> tuple:
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    alpha, bravo = await added(world), await added(world)
    await driven(admin, tenant, alpha, 0)
    await admin.execute("update trips.trips set zone_set_version = 17 where vehicle_id = $1", alpha["id"])
    trips = [
        replayed("current", alpha, 0, 14, "Bravo Stage", "partial", "returned_to_origin", 3900),
        replayed("proposed", alpha, 0, 14, "Bravo Stage", "done", "arrived", 4100),
        replayed("proposed", alpha, 1, 20, None, "partial", "returned_to_origin", 1500),
    ]
    await previewed(admin, tenant, [alpha, bravo], trips)
    return owner, tenant, alpha, bravo


def day_of(vehicle: dict, built: tuple, zone_sets: list[int], current: tuple, proposal: tuple) -> dict:
    side = ("trips", "done", "km")
    return {
        "vehicle_id": vehicle["id"],
        "plate": vehicle["plate"],
        "day": str(DAY),
        "built": dict(zip(side, built, strict=True)),
        "built_zone_sets": zone_sets,
        "current": dict(zip(side, current, strict=True)),
        "proposed": dict(zip(side, proposal, strict=True)),
    }


async def test_an_owner_reads_the_newest_preview_and_one_vehicles_day_side_by_side(world, admin):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    assert (await world.client.get(PREVIEW)).json() == {"preview": None, "days": []}
    owner, tenant, alpha, _ = await seeded(world, admin)

    r = await world.client.get(PREVIEW)
    assert r.status_code == 200, r.text
    body = r.json()
    preview = body["preview"]
    assert {k: preview[k] for k in ("zone_set_version", "live_engine", "live_threshold_version")} == {
        "zone_set_version": 18,
        "live_engine": 2,
        "live_threshold_version": 1,
    }
    assert (preview["proposal_version"], preview["proposed_engine"], bool(preview["proposal_note"])) == (1, 3, True)
    assert "tenant_id" not in preview
    assert body["days"] == [day_of(alpha, (1, 1, 4.2), [17], (1, 0, 3.9), (2, 1, 5.6))]

    r = await world.client.get(f"{PREVIEW}/day", params={"vehicle_id": alpha["id"], "day": str(DAY)})
    assert r.status_code == 200, r.text
    day = r.json()
    assert [(t["end_zone"], t["status"], t["close_reason"], t["distance_m"]) for t in day["built"]] == [
        ("Bravo Stage", "done", "arrived", 4200)
    ]
    assert [(t["end_zone"], t["status"], t["close_reason"], t["distance_m"]) for t in day["current"]] == [
        ("Bravo Stage", "partial", "returned_to_origin", 3900)
    ]
    assert [(t["end_zone"], t["status"], t["close_reason"], t["distance_m"]) for t in day["proposed"]] == [
        ("Bravo Stage", "done", "arrived", 4100),
        (None, "partial", "returned_to_origin", 1500),
    ]
    assert set(day["proposed"][0]) == {
        "started_at",
        "ended_at",
        "start_zone",
        "end_zone",
        "status",
        "close_reason",
        "distance_m",
    }


async def test_the_preview_reaches_only_the_actors_own_fleet(world, admin):
    owner_a, tenant_a, alpha, _ = await seeded(world, admin)
    owner_b, tenant_b = await fleet(world)
    day = {"vehicle_id": alpha["id"], "day": str(DAY)}
    paths = ((PREVIEW, {}), (f"{PREVIEW}/day", day))

    world.act_as(member(owner_a, tenant_b, "owner"))
    for path, params in paths:
        refused(await world.client.get(path, params=params), 403, "not_a_member")
    world.act_as(member(owner_b, tenant_b, "owner"))
    assert (await world.client.get(PREVIEW)).json() == {"preview": None, "days": []}
    assert (await world.client.get(f"{PREVIEW}/day", params=day)).json() == {"built": [], "current": [], "proposed": []}
    world.act_as(staff(await staff_user(world, "support"), "support"))
    for path, params in paths:
        refused(await world.client.get(path, params=params), 403, "permission_denied")
    world.act_as(Actor(user_id=owner_a, kind="owner_user", session_id=uuid4()))
    for path, params in paths:
        refused(await world.client.get(path, params=params), 403, "permission_denied")
    world.act_as(None)
    for path, params in paths:
        assert (await world.client.get(path, params=params)).status_code == 401


async def test_a_scoped_member_sees_only_their_plates_in_the_preview(world, admin):
    _, tenant, alpha, bravo = await seeded(world, admin)
    manager = await scoped_manager(world, admin, tenant, bravo["plate"])
    world.act_as(member(manager, tenant, "manager"))

    assert (await world.client.get(PREVIEW)).json()["days"] == []
    r = await world.client.get(f"{PREVIEW}/day", params={"vehicle_id": alpha["id"], "day": str(DAY)})
    assert r.json() == {"built": [], "current": [], "proposed": []}


async def test_preview_inputs_are_refused_where_the_client_can_see_them(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "viewer"))
    path = f"{PREVIEW}/day"
    vehicle = str(uuid4())
    invalid(await world.client.get(path, params={"vehicle_id": vehicle}), "query.day", "missing")
    invalid(await world.client.get(path, params={"day": str(DAY)}), "query.vehicle_id", "missing")
    invalid(
        await world.client.get(path, params={"vehicle_id": "x", "day": str(DAY)}), "query.vehicle_id", "uuid_parsing"
    )
    r = await world.client.get(path, params={"vehicle_id": vehicle, "day": "2026-02-30"})
    refused(r, 400, "invalid")


async def test_the_preview_only_reads(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        for path in (PREVIEW, f"{PREVIEW}/day"):
            assert (await world.client.request(method, path, json={})).status_code == 405, (method, path)
