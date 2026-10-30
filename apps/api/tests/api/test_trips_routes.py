"""Trip history routes through `create_app` against the published procedures, with a seeded actor in place of the
bearer token: a day's trips newest first and page by page, one trip, each gate (wrong fleet, staff, no fleet, a
vehicle scope) and each refused input. Which trips a member sees is pgTAP's (`db/tests/trips`); the cut of a page is
tested alone in `tests/trips/test_trips_page.py`."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

from rada.identity.actor import Actor
from tests.api.test_fleet_routes import added
from tests.api.world import BOOTSTRAP, fleet, invalid, member, new_phone, refused, staff, staff_user

DAY = date(2026, 10, 20)
AT = datetime(2026, 10, 20, 5, tzinfo=UTC)
MONEY = (15000, 9000)


async def driven(admin, tenant, vehicle: dict, hour: int, *, status="done", reason="arrived", day=DAY, money=MONEY):
    """A trip of `vehicle` that started `hour` hours after `AT`; its id."""
    started = AT + timedelta(hours=hour)
    found = await admin.fetchval(
        "insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, start_zone, end_zone, via,"
        " distance_m, duration_s, max_speed, stops, route_key, expected_cents, taken_cents, close_reason,"
        " operating_day) values ($1, $2, $3, $4, $5, 'Alpha Stage', $6, $7::jsonb, 4200, 900, 61, 2, 'alpha-bravo',"
        " $8, $9, $10, $11) returning id",
        tenant,
        vehicle["id"],
        status,
        started,
        None if status == "live" else started + timedelta(minutes=15),
        None if status == "live" else "Bravo Stage",
        '["Alpha Stage", "Bravo Stage"]',
        *money,
        reason,
        day,
    )
    return str(found)


async def listed(world, **params) -> dict:
    r = await world.client.get("/trips", params={"day": str(DAY), **params})
    assert r.status_code == 200, r.text
    return r.json()


def ids(page: dict) -> list[str]:
    return [t["id"] for t in page["items"]]


async def test_an_owner_reads_a_day_of_trips_page_by_page_and_one_trip(world, admin):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    a, b = await added(world), await added(world)
    first = await driven(admin, tenant, a, 0)
    short = await driven(admin, tenant, b, 1, status="short", reason="turned_back", money=(None, None))
    live = await driven(admin, tenant, a, 2, status="live", reason=None)
    next_day = await driven(admin, tenant, a, 30, day=DAY + timedelta(days=1))

    page = await listed(world)
    assert ids(page) == [live, short, first] and page["before"] is None
    trip = page["items"][2]
    assert datetime.fromisoformat(trip["started_at"]) == AT
    assert datetime.fromisoformat(trip["ended_at"]) == AT + timedelta(minutes=15)
    assert trip == {
        "id": first, "vehicle_id": a["id"], "plate": a["plate"], "status": "done",
        "started_at": trip["started_at"], "ended_at": trip["ended_at"], "start_zone": "Alpha Stage",
        "end_zone": "Bravo Stage", "via": ["Alpha Stage", "Bravo Stage"], "distance_m": 4200, "duration_s": 900,
        "max_speed": 61, "stops": 2, "close_reason": "arrived", "stale_close": False, "expected_cents": 15000,
        "taken_cents": 9000,
    }  # fmt: skip
    assert (page["items"][0]["ended_at"], page["items"][0]["close_reason"], page["items"][0]["end_zone"]) == (
        None,
        None,
        None,
    )
    assert (page["items"][1]["expected_cents"], page["items"][1]["taken_cents"]) == (None, None)

    page = await listed(world, limit=2)
    assert ids(page) == [live, short] and page["before"] == short
    page = await listed(world, limit=2, before=short)
    assert ids(page) == [first] and page["before"] is None
    assert (await listed(world, limit=3))["before"] is None
    for unseen in (str(uuid4()), next_day):
        assert await listed(world, before=unseen) == {"items": [], "before": None}
    assert ids(await listed(world, vehicle_id=a["id"])) == [live, first]
    assert await listed(world, vehicle_id=str(uuid4())) == {"items": [], "before": None}

    r = await world.client.get(f"/trips/{short}")
    assert r.status_code == 200 and r.json() == (await listed(world))["items"][1], r.text
    refused(await world.client.get(f"/trips/{uuid4()}"), 404, "trip_not_found")


async def test_a_viewer_reads_trips_and_a_scoped_manager_only_their_plates(world, admin):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    mine, other = await added(world), await added(world)
    mine_trip = await driven(admin, tenant, mine, 0)
    other_trip = await driven(admin, tenant, other, 1)
    manager = await world.users.user_create(BOOTSTRAP, "owner_user", new_phone(), None, "Scoped Manager", None)
    await admin.execute(
        "insert into tenancy.memberships(tenant_id, user_id, role, vehicle_scope) values ($1, $2, 'manager', $3)",
        tenant,
        manager,
        [mine["plate"]],
    )

    world.act_as(member(owner, tenant, "viewer"))
    assert ids(await listed(world)) == [other_trip, mine_trip]
    world.act_as(member(manager, tenant, "manager"))
    assert ids(await listed(world)) == [mine_trip]
    assert await listed(world, vehicle_id=other["id"]) == {"items": [], "before": None}
    assert await listed(world, before=other_trip) == {"items": [], "before": None}
    refused(await world.client.get(f"/trips/{other_trip}"), 404, "trip_not_found")
    assert (await world.client.get(f"/trips/{mine_trip}")).status_code == 200


async def test_trip_routes_reach_only_the_actors_own_fleet(world, admin):
    owner_a, tenant_a = await fleet(world)
    owner_b, tenant_b = await fleet(world)
    world.act_as(member(owner_a, tenant_a, "owner"))
    theirs = await driven(admin, tenant_a, await added(world), 0)
    paths = ("/trips", f"/trips/{theirs}")
    params = {"day": str(DAY)}

    world.act_as(member(owner_a, tenant_b, "owner"))
    for path in paths:
        refused(await world.client.get(path, params=params), 403, "not_a_member")
    world.act_as(member(owner_b, tenant_b, "owner"))
    refused(await world.client.get(f"/trips/{theirs}"), 404, "trip_not_found")
    assert await listed(world) == {"items": [], "before": None}
    assert await listed(world, before=theirs) == {"items": [], "before": None}
    world.act_as(staff(await staff_user(world, "support"), "support"))
    for path in paths:
        refused(await world.client.get(path, params=params), 403, "permission_denied")
    world.act_as(Actor(user_id=owner_a, kind="owner_user", session_id=uuid4()))
    for path in paths:
        refused(await world.client.get(path, params=params), 403, "permission_denied")
    world.act_as(None)
    for path in paths:
        assert (await world.client.get(path, params=params)).status_code == 401


def invalid_at(r, path: str) -> None:
    refused(r, 400, "invalid")
    assert path in {f["path"] for f in r.json()["error"]["fields"]}, r.text


async def test_trip_inputs_are_refused_where_the_client_can_see_them(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "viewer"))
    day = {"day": str(DAY)}
    invalid(await world.client.get("/trips"), "query.day", "missing")
    invalid_at(await world.client.get("/trips", params={"day": "2026-02-30"}), "query.day")
    invalid(await world.client.get("/trips", params=day | {"limit": 0}), "query.limit", "greater_than_equal")
    invalid(await world.client.get("/trips", params=day | {"limit": 201}), "query.limit", "less_than_equal")
    invalid(await world.client.get("/trips", params=day | {"before": "x"}), "query.before", "uuid_parsing")
    invalid(await world.client.get("/trips", params=day | {"vehicle_id": "x"}), "query.vehicle_id", "uuid_parsing")
    invalid(await world.client.get("/trips/not-a-trip"), "path.trip_id", "uuid_parsing")


async def basic(admin, tenant) -> None:
    await admin.execute(
        "insert into billing.subscriptions(tenant_id, from_at, package_code, kind, applies_on, set_by)"
        " values ($1, now(), 'basic', 'other', billing.day_of(now()), $2)",
        tenant,
        BOOTSTRAP,
    )


async def test_a_fleet_whose_package_has_no_payments_sees_no_trip_money(world, admin):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    trip = await driven(admin, tenant, await added(world), 0)
    await basic(admin, tenant)
    (listed_trip,) = (await listed(world))["items"]
    one = (await world.client.get(f"/trips/{trip}")).json()
    assert {(t["expected_cents"], t["taken_cents"]) for t in (listed_trip, one)} == {(None, None)}
