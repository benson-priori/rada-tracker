"""The staff routes over vehicles, through `create_app` against the published procedures, with a seeded actor in
place of the bearer token: the office's list across fleets and the move of a vehicle to another fleet as the client
sees them, each gate (the permission, a super's alone, and the step-up on the move only) and a body that takes the
destination and the reason and nothing else. The rules themselves - what travels, what stays, what blocks a move, and
how the list filters and pages - are pgTAP's (`db/tests/fleet/vehicle_reassign.sql`,
`db/tests/fleet/staff_vehicles_list.sql`). The list spans every fleet, including the ones other tests leave behind,
so each assertion here searches for its own plates."""

import random
import string
from uuid import uuid4

from rada.identity.actor import Actor
from tests.api.world import BOOTSTRAP, fleet, invalid, member, refused, staff, staff_user

VEHICLES = "/fleet/vehicles"
OFFICE = "/staff/vehicles"


def reassign(vehicle) -> str:
    return f"/staff/vehicles/{vehicle}/reassign"


def new_plate() -> str:
    letters = random.choices(string.ascii_uppercase, k=3)
    return f"K{letters[0]}{letters[1]} {random.randint(0, 999):03d}{letters[2]}"


async def a_vehicle(world) -> tuple[str, str, str]:
    """A fleet with one vehicle, and a second fleet to move it to."""
    owner, tenant = await fleet(world)
    _, other = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    r = await world.client.post(VEHICLES, json={"plate": new_plate()})
    assert r.status_code == 201, r.text
    return r.json()["id"], str(tenant), str(other)


async def test_a_stepped_up_super_moves_a_vehicle_to_another_fleet(world):
    vehicle, tenant, other = await a_vehicle(world)
    world.act_as(staff(BOOTSTRAP, "super", step_up=True))
    body = {"to_tenant": other, "reason": "enrolled under the wrong sacco"}
    r = await world.client.post(reassign(vehicle), json=body)
    assert r.status_code == 200, r.text
    assert r.json()["vehicle_id"] == vehicle and r.json()["tenant_id"] == other, r.text

    refused(await world.client.post(reassign(vehicle), json=body), 400, "same_tenant")
    refused(
        await world.client.post(reassign(vehicle), json={"to_tenant": str(uuid4()), "reason": "nowhere"}),
        404,
        "tenant_not_found",
    )
    refused(
        await world.client.post(reassign(str(uuid4())), json={"to_tenant": tenant, "reason": "no such vehicle"}),
        404,
        "vehicle_not_found",
    )


async def test_only_a_stepped_up_super_may_move_a_vehicle(world):
    vehicle, _, other = await a_vehicle(world)
    body = {"to_tenant": other, "reason": "wrong fleet"}
    owner, own_tenant = await fleet(world)
    for actor in (
        staff(await staff_user(world, "ops"), "ops", step_up=True),
        staff(await staff_user(world, "finance"), "finance", step_up=True),
        staff(await staff_user(world, "support"), "support", step_up=True),
        member(owner, own_tenant, "owner"),
        Actor(user_id=owner, kind="owner_user", session_id=uuid4()),
    ):
        world.act_as(actor)
        refused(await world.client.post(reassign(vehicle), json=body), 403, "permission_denied")

    world.act_as(staff(BOOTSTRAP, "super"))
    refused(await world.client.post(reassign(vehicle), json=body), 403, "step_up_required")
    world.act_as(None)
    refused(await world.client.post(reassign(vehicle), json=body), 401, "unauthenticated")

    world.act_as(staff(BOOTSTRAP, "super", step_up=True))
    assert (await world.client.post(reassign(vehicle), json=body)).status_code == 200


async def test_the_body_takes_the_destination_and_the_reason_and_nothing_else(world):
    vehicle, _, other = await a_vehicle(world)
    world.act_as(staff(BOOTSTRAP, "super", step_up=True))
    invalid(
        await world.client.post(reassign(vehicle), json={"to_tenant": other, "reason": "why", "plate": "KDA 001A"}),
        "body.plate",
        "extra_forbidden",
    )
    invalid(
        await world.client.post(reassign(vehicle), json={"to_tenant": other, "reason": "why", "tenant_id": other}),
        "body.tenant_id",
        "extra_forbidden",
    )
    invalid(await world.client.post(reassign(vehicle), json={"to_tenant": other}), "body.reason", "missing")
    invalid(await world.client.post(reassign(vehicle), json={"reason": "why"}), "body.to_tenant", "missing")
    invalid(
        await world.client.post(reassign(vehicle), json={"to_tenant": other, "reason": "   "}),
        "body.reason",
        "string_too_short",
    )
    invalid(
        await world.client.post(reassign(vehicle), json={"to_tenant": other, "reason": "x" * 201}),
        "body.reason",
        "string_too_long",
    )
    invalid(
        await world.client.post(reassign(vehicle), json={"to_tenant": "not-a-fleet", "reason": "why"}),
        "body.to_tenant",
        "uuid_parsing",
    )
    assert (await world.client.post(reassign(vehicle), json={"to_tenant": other, "reason": "why"})).status_code == 200


async def a_fleet_with(world, plate: str) -> tuple[str, str]:
    """A fleet of its own holding one vehicle with the plate given."""
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    r = await world.client.post(VEHICLES, json={"plate": plate})
    assert r.status_code == 201, r.text
    return r.json()["id"], str(tenant)


async def test_the_office_lists_vehicles_across_fleets_with_their_fleet_and_pages_in_plate_order(world):
    token = f"{random.randint(0, 999):03d}{random.choice(string.ascii_uppercase)}"
    _, first_fleet = await a_fleet_with(world, f"KAA {token}")
    _, second_fleet = await a_fleet_with(world, f"KAB {token}")
    world.act_as(staff(BOOTSTRAP, "super"))

    r = await world.client.get(OFFICE, params={"q": token})
    assert r.status_code == 200, r.text
    page = r.json()
    assert page["total"] == 2, page
    assert [i["plate"] for i in page["items"]] == [f"KAA {token}", f"KAB {token}"], page
    assert {i["tenant_id"] for i in page["items"]} == {first_fleet, second_fleet}, page
    assert all(i["tenant_name"] for i in page["items"]), page

    one = (await world.client.get(OFFICE, params={"q": token, "limit": 1})).json()
    assert [i["plate"] for i in one["items"]] == [f"KAA {token}"] and one["total"] == 2, one
    two = (await world.client.get(OFFICE, params={"q": token, "limit": 1, "offset": 1})).json()
    assert [i["plate"] for i in two["items"]] == [f"KAB {token}"] and two["total"] == 2, two
    past = (await world.client.get(OFFICE, params={"q": token, "offset": 9})).json()
    assert past == {"items": [], "total": 2}, past
    literal = (await world.client.get(OFFICE, params={"q": f"{token}%"})).json()
    assert literal == {"items": [], "total": 0}, literal


async def test_only_a_super_sees_the_office_list_and_it_needs_no_step_up(world):
    owner, tenant = await fleet(world)
    for actor in (
        staff(await staff_user(world, "ops"), "ops", step_up=True),
        staff(await staff_user(world, "finance"), "finance", step_up=True),
        staff(await staff_user(world, "support"), "support", step_up=True),
        member(owner, tenant, "owner"),
        Actor(user_id=owner, kind="owner_user", session_id=uuid4()),
    ):
        world.act_as(actor)
        refused(await world.client.get(OFFICE), 403, "permission_denied")

    world.act_as(None)
    refused(await world.client.get(OFFICE), 401, "unauthenticated")
    world.act_as(staff(BOOTSTRAP, "super"))
    assert (await world.client.get(OFFICE, params={"limit": 1})).status_code == 200


async def test_the_office_list_refuses_a_query_it_does_not_know(world):
    world.act_as(staff(BOOTSTRAP, "super"))
    invalid(await world.client.get(OFFICE, params={"q": "x" * 61}), "query.q", "string_pattern_mismatch")
    invalid(await world.client.get(OFFICE, params={"status": "scrapped"}), "query.status", "literal_error")
    invalid(await world.client.get(OFFICE, params={"limit": 0}), "query.limit", "greater_than_equal")
    invalid(await world.client.get(OFFICE, params={"limit": 501}), "query.limit", "less_than_equal")
    invalid(await world.client.get(OFFICE, params={"offset": -1}), "query.offset", "greater_than_equal")
