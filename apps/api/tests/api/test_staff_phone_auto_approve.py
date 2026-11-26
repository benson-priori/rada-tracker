"""The office's auto-approve switch for a technician's new phones, through `create_app` against the published
procedures. Staff are seeded actors so each gate is seen as the client sees it; the technician signs in and registers
for real, so the phone the switch lets through is the one `POST /devices/register` stored. Runs against the local
throwaway database only."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from tests.api.world import (
    BOOTSTRAP,
    World,
    fleet,
    invalid,
    member,
    new_email,
    new_phone,
    refused,
    sign_in,
    staff,
    staff_user,
)

PHONES = "/staff/technician-phones"
LIST = f"{PHONES}/auto-approvals"


def switch(user: UUID | str) -> str:
    return f"{PHONES}/{user}/auto-approve"


def days(n: int) -> str:
    return (datetime.now(UTC) + timedelta(days=n)).isoformat()


async def technician(world: World, name: str = "Otieno Fundi") -> tuple[UUID, str, str]:
    phone, email = new_phone(), new_email()
    uid = await world.users.user_create(BOOTSTRAP, "technician", phone, email, name, "in_house")
    return uid, phone, email


async def editor(world: World) -> None:
    world.act_as(staff(await staff_user(world, "ops"), "ops", step_up=True))


async def listed(world: World, *users: UUID) -> list[dict]:
    r = await world.client.get(LIST)
    assert r.status_code == 200, r.text
    assert set(r.json()) == {"items"}
    return [i for i in r.json()["items"] if UUID(i["user_id"]) in users]


async def test_turning_the_switch_on_answers_the_switch_and_a_repeat_replaces_the_date(world):
    tech, phone, _ = await technician(world)
    await editor(world)

    first = days(3)
    r = await world.client.put(switch(tech), json={"until": first})
    assert r.status_code == 200, r.text
    assert set(r.json()) == {"user_id", "until", "set_at"}
    assert r.json()["user_id"] == str(tech)
    assert datetime.fromisoformat(r.json()["until"]) == datetime.fromisoformat(first)

    later = days(10)
    r = await world.client.put(switch(tech), json={"until": later})
    assert r.status_code == 200, r.text
    (item,) = await listed(world, tech)
    assert set(item) == {"user_id", "name", "phone", "until", "set_at"}
    assert (item["name"], item["phone"]) == ("Otieno Fundi", phone)
    assert datetime.fromisoformat(item["until"]) == datetime.fromisoformat(later)


async def test_the_list_runs_soonest_to_end_first_and_turning_off_is_idempotent(world):
    late, _, _ = await technician(world, "Late Fundi")
    soon, _, _ = await technician(world, "Soon Fundi")
    await editor(world)
    assert (await world.client.put(switch(late), json={"until": days(9)})).status_code == 200
    assert (await world.client.put(switch(soon), json={"until": days(2)})).status_code == 200
    assert [UUID(i["user_id"]) for i in await listed(world, late, soon)] == [soon, late]

    for _ in range(2):
        r = await world.client.delete(switch(soon))
        assert (r.status_code, r.content) == (204, b""), r.text
    assert [UUID(i["user_id"]) for i in await listed(world, late, soon)] == [late]
    assert (await world.client.delete(switch(uuid4()))).status_code == 204


async def test_a_switched_on_technicians_new_phone_is_active_on_registration(world):
    tech, _, email = await technician(world)
    auth = await sign_in(world, email)
    register = {"json": {"name": "Old Android", "platform": "android"}, "headers": auth}
    assert (await world.client.post("/devices/register", **register)).json()["status"] == "active"

    await editor(world)
    assert (await world.client.put(switch(tech), json={"until": days(1)})).status_code == 200
    world.act_as(None)
    r = await world.client.post("/devices/register", json={"name": "New Android", "platform": "android"}, headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "active"


async def test_the_body_takes_only_an_until_with_its_offset(world):
    tech, _, _ = await technician(world)
    await editor(world)
    smuggled = {"until": days(3), "user_id": str(uuid4())}
    invalid(await world.client.put(switch(tech), json=smuggled), "body.user_id", "extra_forbidden")
    invalid(
        await world.client.put(switch(tech), json={"until": days(3), "set_by": str(BOOTSTRAP)}),
        "body.set_by",
        "extra_forbidden",
    )
    naive = (datetime.now() + timedelta(days=3)).replace(microsecond=0).isoformat()
    invalid(await world.client.put(switch(tech), json={"until": naive}), "body.until", "timezone_aware")
    invalid(await world.client.put(switch(tech), json={}), "body.until", "missing")
    invalid(await world.client.put(switch("not-an-id"), json={"until": days(3)}), "path.user_id", "uuid_parsing")
    assert await listed(world, tech) == []


async def test_the_database_refusals_reach_the_client_as_their_own_codes(world):
    tech, _, _ = await technician(world)
    await editor(world)
    refused(await world.client.put(switch(tech), json={"until": days(-1)}), 400, "until_invalid")
    refused(await world.client.put(switch(uuid4()), json={"until": days(3)}), 404, "technician_unknown")
    other_staff = await staff_user(world, "support")
    refused(await world.client.put(switch(other_staff), json={"until": days(3)}), 404, "technician_unknown")
    owner, _ = await fleet(world)
    refused(await world.client.put(switch(owner), json={"until": days(3)}), 404, "technician_unknown")

    await world.users.user_set_status(BOOTSTRAP, tech, "disabled")
    refused(await world.client.put(switch(tech), json={"until": days(3)}), 409, "user_disabled")
    assert await listed(world, tech) == []


async def test_only_technician_editors_with_step_up_switch_and_fleet_members_see_nothing(world):
    tech, _, email = await technician(world)
    auth = await sign_in(world, email)
    body = {"until": days(3)}

    ops = await staff_user(world, "ops")
    world.act_as(staff(ops, "ops"))
    refused(await world.client.put(switch(tech), json=body), 403, "step_up_required")
    refused(await world.client.delete(switch(tech)), 403, "step_up_required")
    assert (await world.client.get(LIST)).status_code == 200

    support = await staff_user(world, "support")
    world.act_as(staff(support, "support", step_up=True))
    assert (await world.client.get(LIST)).status_code == 200
    refused(await world.client.put(switch(tech), json=body), 403, "permission_denied")
    refused(await world.client.delete(switch(tech)), 403, "permission_denied")

    finance = await staff_user(world, "finance")
    owner, tenant = await fleet(world)
    for who in (staff(finance, "finance", step_up=True), member(owner, tenant, "owner")):
        world.act_as(who)
        refused(await world.client.get(LIST), 403, "permission_denied")
        refused(await world.client.put(switch(tech), json=body), 403, "permission_denied")
        refused(await world.client.delete(switch(tech)), 403, "permission_denied")

    world.act_as(None)
    refused(await world.client.get(LIST, headers=auth), 403, "permission_denied")
    refused(await world.client.put(switch(tech), json=body, headers=auth), 403, "permission_denied")
    refused(await world.client.delete(switch(tech), headers=auth), 403, "permission_denied")

    refused(await world.client.get(LIST), 401, "unauthenticated")
    refused(await world.client.put(switch(tech), json=body), 401, "unauthenticated")
    refused(await world.client.delete(switch(tech)), 401, "unauthenticated")

    world.act_as(staff(ops, "ops", step_up=True))
    assert await listed(world, tech) == []
