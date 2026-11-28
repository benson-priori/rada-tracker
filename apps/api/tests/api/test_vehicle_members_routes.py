"""The vehicle-first scope route through `create_app` against the published procedure: the owner's round trip and
what it does to what each member can actually see, every gate (wrong role, wrong fleet, no step-up) and each refused
body as the client sees it. The rules themselves are pgTAP's (`db/tests/tenancy/vehicle_members_set.sql`)."""

import random
import string
from uuid import UUID, uuid4

import pytest

from rada.api.routers import vehicle_members
from tests.api.world import BOOTSTRAP, World, fleet, invalid, member, new_phone, refused

VEHICLES = "/fleet/vehicles"
TEMPLATE = "/fleet/vehicles/{vehicle_id}/members"


@pytest.fixture(autouse=True)
def route(world: World) -> None:
    """The router is its own module, so the test mounts it when `create_app` has not (yet) been told to. Once the
    include_router line lands in app.py this fixture finds the path already there and leaves it alone."""
    if TEMPLATE not in {getattr(r, "path", None) for r in world.app.routes}:
        world.app.include_router(vehicle_members.router)


def new_plate() -> str:
    letters = random.choices(string.ascii_uppercase, k=3)
    return f"K{letters[0]}{letters[1]} {random.randint(0, 999):03d}{letters[2]}"


async def joined(admin, tenant: UUID, world: World, role: str, scope: list[str] | None = None) -> UUID:
    """A second member of the fleet, with the vehicle scope the owner would have given them."""
    user = await world.users.user_create(BOOTSTRAP, "owner_user", new_phone(), None, f"A {role}", None)
    await admin.execute(
        "insert into tenancy.memberships(tenant_id, user_id, role, vehicle_scope) values ($1, $2, $3, $4)",
        tenant,
        user,
        role,
        scope,
    )
    return user


async def added(world: World, plate: str | None = None) -> dict:
    r = await world.client.post(VEHICLES, json={"plate": plate or new_plate()})
    assert r.status_code == 201, r.text
    return r.json()


def path(vehicle: str) -> str:
    return f"{VEHICLES}/{vehicle}/members"


async def test_the_owner_says_which_members_a_vehicle_belongs_to(world, admin):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    one, two = await added(world), await added(world)
    gains = await joined(admin, tenant, world, "member", [two["plate"]])
    loses = await joined(admin, tenant, world, "member", [one["plate"], two["plate"]])
    sees_all = await joined(admin, tenant, world, "member", None)

    r = await world.client.put(path(one["id"]), json={"user_ids": [str(gains)]})
    assert r.status_code == 204, r.text

    world.act_as(member(gains, tenant, "member"))
    assert sorted(v["plate"] for v in (await world.client.get(VEHICLES)).json()["items"]) == sorted(
        [one["plate"], two["plate"]]
    )
    world.act_as(member(loses, tenant, "member"))
    assert [v["plate"] for v in (await world.client.get(VEHICLES)).json()["items"]] == [two["plate"]]
    refused(await world.client.get(f"{VEHICLES}/{one['id']}"), 404, "vehicle_not_found")
    world.act_as(member(sees_all, tenant, "member"))
    assert len((await world.client.get(VEHICLES)).json()["items"]) == 2


async def test_an_empty_list_scopes_the_vehicle_to_nobody(world, admin):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    one = await added(world)
    scoped = await joined(admin, tenant, world, "member", [one["plate"]])

    assert (await world.client.put(path(one["id"]), json={"user_ids": []})).status_code == 204
    world.act_as(member(scoped, tenant, "member"))
    assert (await world.client.get(VEHICLES)).json() == {"items": [], "total": 0}


async def test_only_the_team_manager_with_a_step_up_may_rescope(world, admin):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    one = await added(world)
    body = {"user_ids": [str(owner)]}

    for role in ("manager", "viewer", "member"):
        world.act_as(member(await joined(admin, tenant, world, role), tenant, role))
        refused(await world.client.put(path(one["id"]), json=body), 403, "permission_denied")

    world.act_as(member(owner, tenant, "owner", step_up=False))
    refused(await world.client.put(path(one["id"]), json=body), 403, "step_up_required")


async def test_another_fleets_vehicle_and_member_are_not_there(world, admin):
    owner, tenant = await fleet(world)
    other_owner, other_tenant = await fleet(world)
    world.act_as(member(other_owner, other_tenant, "owner"))
    theirs = await added(world)

    world.act_as(member(owner, tenant, "owner"))
    mine = await added(world)
    refused(await world.client.put(path(theirs["id"]), json={"user_ids": []}), 404, "vehicle_not_found")
    refused(await world.client.put(path(str(uuid4())), json={"user_ids": []}), 404, "vehicle_not_found")
    refused(await world.client.put(path(mine["id"]), json={"user_ids": [str(other_owner)]}), 400, "member_unknown")


async def test_the_body_names_the_members_and_nothing_else(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    one = await added(world)

    invalid(
        await world.client.put(path(one["id"]), json={"user_ids": [str(owner)], "role": "manager"}),
        "body.role",
        "extra_forbidden",
    )
    invalid(
        await world.client.put(path(one["id"]), json={"user_ids": [str(owner)], "vehicle_scope": ["KDA 001A"]}),
        "body.vehicle_scope",
        "extra_forbidden",
    )
    invalid(await world.client.put(path(one["id"]), json={}), "body.user_ids", "missing")
    invalid(
        await world.client.put(path(one["id"]), json={"user_ids": ["not-a-uuid"]}), "body.user_ids.0", "uuid_parsing"
    )
    invalid(await world.client.put(path("not-a-uuid"), json={"user_ids": []}), "path.vehicle_id", "uuid_parsing")
