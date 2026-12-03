"""The noise-run routes through `create_app` against the published procedures, with a seeded actor in place of the
bearer token: what a fleet shows, the owner's own choice over the office's value, the office's platform default and
per-fleet value, one vehicle's runs on a day, and each gate as the client sees it (the permission, the step-up, the
fleet from the session and never from the body, another fleet's id in the path, and another fleet's vehicle or one
outside a manager's scope in the query).

The resolution itself (owner over fleet over platform over hidden) is pgTAP's; here it is proved only as far as a
client can see it."""

import dataclasses
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from tests.api.test_fleet_routes import added
from tests.api.test_trips_routes import scoped_manager
from tests.api.world import BOOTSTRAP, fleet, invalid, member, refused, staff, staff_user

VISIBILITY = "/fleet/noise-runs/visibility"
RUNS = "/fleet/noise-runs"
OFFICE = "/staff/noise-visibility"
KINDS = ("loop", "garage", "car_wash", "fuel", "positioning")
DAY = "2026-11-04"
AT = datetime(2026, 11, 4, 6, tzinfo=UTC)


def shown(body: dict) -> dict:
    return {item["kind"]: item["shown"] for item in body["items"]}


async def ran(admin, tenant, vehicle: dict, kind: str, hour: int = 0) -> None:
    """A noise run of `vehicle`, `hour` hours after `AT`, as the engine records one."""
    started = AT + timedelta(hours=hour)
    await admin.execute(
        "insert into trips.excursions(vehicle_id, tenant_id, zone, exited_at, returned_at, distance_m, engine_version,"
        " kind) values ($1, $2, 'Alpha Stage', $3, $4, 800, 3, $5)",
        vehicle["id"],
        tenant,
        started,
        started + timedelta(minutes=30),
        kind,
    )


async def day_of(world, vehicle: dict):
    return await world.client.get(RUNS, params={"vehicle_id": vehicle["id"], "day": DAY})


async def test_every_kind_is_hidden_until_somebody_shows_it(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    r = await world.client.get(VISIBILITY)
    assert r.status_code == 200, r.text
    assert shown(r.json()) == dict.fromkeys(KINDS, False)
    assert all(set(item) == {"kind", "shown", "owner"} for item in r.json()["items"]), (
        "which layer decided stays inside"
    )


async def test_an_owner_shows_a_kind_for_their_own_fleet_and_clearing_it_follows_the_office_again(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))

    r = await world.client.put(VISIBILITY, json={"kind": "car_wash", "shown": True})
    assert r.status_code == 200, r.text
    assert shown(r.json()) == dict.fromkeys(KINDS, False) | {"car_wash": True}
    assert shown((await world.client.get(VISIBILITY)).json())["car_wash"] is True

    cleared = await world.client.put(VISIBILITY, json={"kind": "car_wash", "shown": None})
    assert cleared.status_code == 200, cleared.text
    assert shown(cleared.json()) == dict.fromkeys(KINDS, False)


async def test_the_owners_choice_wins_over_the_value_the_office_set(world):
    owner, tenant = await fleet(world)
    world.act_as(staff(BOOTSTRAP, "super"))
    office = await world.client.patch(f"{OFFICE}/fleets/{tenant}", json={"kind": "loop", "shown": True})
    assert office.status_code == 200, office.text

    world.act_as(member(owner, tenant, "owner"))
    assert shown((await world.client.get(VISIBILITY)).json())["loop"] is True
    await world.client.put(VISIBILITY, json={"kind": "loop", "shown": False})
    assert shown((await world.client.get(VISIBILITY)).json())["loop"] is False

    world.act_as(staff(BOOTSTRAP, "super"))
    layers = {i["kind"]: i for i in (await world.client.get(f"{OFFICE}/fleets/{tenant}")).json()["items"]}
    assert (layers["loop"]["fleet"], layers["loop"]["owner"], layers["loop"]["shown"]) == (True, False, False)


async def test_a_viewer_reads_but_never_sets_and_a_vehicle_scoped_manager_cannot_set_either(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "viewer"))
    assert (await world.client.get(VISIBILITY)).status_code == 200
    refused(await world.client.put(VISIBILITY, json={"kind": "loop", "shown": True}), 403, "permission_denied")

    scoped = dataclasses.replace(member(owner, tenant, "manager"), vehicle_scope=frozenset({"KDK 412B"}))
    world.act_as(scoped)
    refused(await world.client.put(VISIBILITY, json={"kind": "loop", "shown": True}), 403, "permission_denied")


async def test_the_fleet_comes_from_the_session_and_never_from_the_body(world):
    owner, tenant = await fleet(world)
    other_owner, other = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))

    invalid(
        await world.client.put(VISIBILITY, json={"kind": "loop", "shown": True, "tenant_id": str(other)}),
        "body.tenant_id",
        "extra_forbidden",
    )
    invalid(
        await world.client.put(VISIBILITY, json={"kind": "loop", "shown": True, "scope": "platform"}),
        "body.scope",
        "extra_forbidden",
    )
    await world.client.put(VISIBILITY, json={"kind": "loop", "shown": True})

    world.act_as(member(other_owner, other, "owner"))
    assert shown((await world.client.get(VISIBILITY)).json())["loop"] is False, "another fleet is untouched"


async def test_a_kind_the_engine_does_not_record_is_refused_here(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    invalid(
        await world.client.put(VISIBILITY, json={"kind": "shopping", "shown": True}),
        "body.kind",
        "literal_error",
    )


async def test_an_owner_sees_their_own_choice_and_clearing_it_follows_the_office_whichever_layer_that_is(world):
    owner, tenant = await fleet(world)
    world.act_as(staff(await staff_user(world, "ops"), "ops"))
    await world.client.patch(f"{OFFICE}/fleets/{tenant}", json={"kind": "fuel", "shown": True})

    world.act_as(member(owner, tenant, "owner"))
    following = {i["kind"]: i for i in (await world.client.get(VISIBILITY)).json()["items"]}
    assert following["fuel"] == {"kind": "fuel", "shown": True, "owner": None}, "the office layer is not named"
    assert following["loop"] == {"kind": "loop", "shown": False, "owner": None}

    set_it = await world.client.put(VISIBILITY, json={"kind": "fuel", "shown": False})
    assert {i["kind"]: i for i in set_it.json()["items"]}["fuel"] == {"kind": "fuel", "shown": False, "owner": False}

    cleared = await world.client.put(VISIBILITY, json={"kind": "fuel", "shown": None})
    assert {i["kind"]: i for i in cleared.json()["items"]}["fuel"] == {"kind": "fuel", "shown": True, "owner": None}


async def test_a_vehicles_day_lists_the_shown_kinds_newest_first_and_nothing_of_a_hidden_kind(world, admin):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    vehicle = await added(world)
    await ran(admin, tenant, vehicle, "car_wash")
    await ran(admin, tenant, vehicle, "fuel", 1)
    await ran(admin, tenant, vehicle, "garage", 2)
    assert (await day_of(world, vehicle)).json()["items"] == []

    for kind in ("car_wash", "fuel"):
        await world.client.put(VISIBILITY, json={"kind": kind, "shown": True})
    r = await day_of(world, vehicle)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"vehicle_id", "items"} and body["vehicle_id"] == vehicle["id"]
    assert [item["kind"] for item in body["items"]] == ["fuel", "car_wash"]
    assert set(body["items"][0]) == {"kind", "place", "started_at", "ended_at", "distance_m", "loops"}


async def test_another_fleets_vehicle_reads_exactly_as_one_that_does_not_exist(world, admin):
    other_owner, other = await fleet(world)
    world.act_as(member(other_owner, other, "owner"))
    theirs = await added(world)
    await ran(admin, other, theirs, "car_wash")
    await world.client.put(VISIBILITY, json={"kind": "car_wash", "shown": True})
    assert len((await day_of(world, theirs)).json()["items"]) == 1, "the run is there to be read"

    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    await world.client.put(VISIBILITY, json={"kind": "car_wash", "shown": True})
    cross = await day_of(world, theirs)
    missing = await day_of(world, {"id": str(uuid4())})
    refused(cross, 404, "vehicle_not_found")
    refused(missing, 404, "vehicle_not_found")
    assert cross.json()["error"].keys() == missing.json()["error"].keys()


async def test_a_vehicle_outside_a_managers_scope_is_not_found_and_the_one_inside_it_lists(world, admin):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    mine, not_mine = await added(world), await added(world)
    for vehicle in (mine, not_mine):
        await ran(admin, tenant, vehicle, "car_wash")
    await world.client.put(VISIBILITY, json={"kind": "car_wash", "shown": True})

    manager = await scoped_manager(world, admin, tenant, mine["plate"])
    world.act_as(member(manager, tenant, "manager"))
    assert len((await day_of(world, mine)).json()["items"]) == 1
    refused(await day_of(world, not_mine), 404, "vehicle_not_found")


async def test_a_session_the_database_does_not_know_as_a_member_reads_and_sets_nothing(world):
    _, tenant = await fleet(world)
    stranger, _ = await fleet(world)
    world.act_as(member(stranger, tenant, "owner"))
    refused(await world.client.get(VISIBILITY), 403, "not_a_member")
    refused(await world.client.put(VISIBILITY, json={"kind": "loop", "shown": True}), 403, "not_a_member")


async def test_the_office_sets_a_platform_default_with_the_permission_and_no_step_up(world):
    finance = await staff_user(world, "finance")

    world.act_as(staff(finance, "finance", step_up=True))
    refused(await world.client.get(OFFICE), 403, "permission_denied")
    refused(await world.client.patch(OFFICE, json={"kind": "fuel", "shown": True}), 403, "permission_denied")
    for_a_fleet = await world.client.patch(f"{OFFICE}/fleets/{uuid4()}", json={"kind": "fuel", "shown": True})
    refused(for_a_fleet, 403, "permission_denied")

    world.act_as(staff(BOOTSTRAP, "super"))
    r = await world.client.patch(OFFICE, json={"kind": "fuel", "shown": True})
    assert r.status_code == 200, r.text
    assert {i["kind"]: i["platform"] for i in r.json()["items"]}["fuel"] is True
    await world.client.patch(OFFICE, json={"kind": "fuel", "shown": False})


async def test_the_platform_default_takes_no_null_and_no_fleet(world):
    world.act_as(staff(BOOTSTRAP, "super"))
    invalid(await world.client.patch(OFFICE, json={"kind": "fuel", "shown": None}), "body.shown", "bool_type")
    invalid(
        await world.client.patch(OFFICE, json={"kind": "fuel", "shown": True, "tenant_id": str(uuid4())}),
        "body.tenant_id",
        "extra_forbidden",
    )


async def test_the_fleet_the_office_writes_comes_from_the_path_and_never_from_the_body(world):
    _, tenant = await fleet(world)
    _, other = await fleet(world)
    world.act_as(staff(BOOTSTRAP, "super"))
    path = f"{OFFICE}/fleets/{tenant}"
    invalid(
        await world.client.patch(path, json={"kind": "loop", "shown": True, "tenant_id": str(other)}),
        "body.tenant_id",
        "extra_forbidden",
    )
    invalid(
        await world.client.patch(path, json={"kind": "loop", "shown": True, "owner": False}),
        "body.owner",
        "extra_forbidden",
    )
    layers = await world.client.get(f"{OFFICE}/fleets/{other}")
    assert all(item["fleet"] is None for item in layers.json()["items"])


async def test_ops_staff_read_and_set_the_office_panel_as_a_super_does(world):
    _, tenant = await fleet(world)
    world.act_as(staff(await staff_user(world, "ops"), "ops"))
    r = await world.client.patch(f"{OFFICE}/fleets/{tenant}", json={"kind": "garage", "shown": True})
    assert r.status_code == 200, r.text
    assert {i["kind"]: i["fleet"] for i in r.json()["items"]}["garage"] is True


async def test_a_fleet_id_the_office_does_not_know_is_not_found(world):
    world.act_as(staff(BOOTSTRAP, "super"))
    stranger = uuid4()
    refused(await world.client.get(f"{OFFICE}/fleets/{stranger}"), 404, "tenant_not_found")
    refused(
        await world.client.patch(f"{OFFICE}/fleets/{stranger}", json={"kind": "loop", "shown": True}),
        404,
        "tenant_not_found",
    )


async def test_a_member_never_reaches_the_office_routes_for_their_own_fleet_or_anothers(world):
    owner, tenant = await fleet(world)
    _, other = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    for path in (OFFICE, f"{OFFICE}/fleets/{tenant}", f"{OFFICE}/fleets/{other}"):
        refused(await world.client.get(path), 403, "permission_denied")
    refused(
        await world.client.patch(f"{OFFICE}/fleets/{tenant}", json={"kind": "loop", "shown": True}),
        403,
        "permission_denied",
    )


async def test_the_bootstrap_super_sees_the_platform_layer_alone_with_no_fleet_named(world):
    world.act_as(staff(BOOTSTRAP, "super"))
    r = await world.client.get(OFFICE)
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert [i["kind"] for i in items] == list(KINDS)
    assert all(i["fleet"] is None and i["owner"] is None for i in items)
