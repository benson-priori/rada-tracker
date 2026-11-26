"""Ownership transfer routes: the authorization edges the procedures and dependencies enforce. The full flow is
proven in the pgTAP tests; here we only check who may reach each route."""

from dataclasses import replace
from uuid import UUID, uuid4

from rada.identity.actor import Actor
from tests.api.world import World, fleet, member, new_phone, refused, staff, staff_user, stepped


async def _start(world: World) -> tuple[UUID, UUID, UUID]:
    """An owner starts a transfer; returns (tenant, transfer_id, target_user)."""
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    r = await world.client.post("/fleet/ownership-transfers", json={"phone": new_phone()})
    assert r.status_code == 201, r.text
    body = r.json()["transfer"]
    return tenant, UUID(body["id"]), UUID(body["to_user"])


async def test_a_manager_cannot_start_a_transfer(world: World):
    owner, tenant = await fleet(world)
    world.act_as(member(uuid4(), tenant, "manager"))
    refused(
        await world.client.post("/fleet/ownership-transfers", json={"phone": new_phone()}), 403, "permission_denied"
    )


async def test_start_without_step_up_is_refused(world: World):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner", step_up=False))
    refused(await world.client.post("/fleet/ownership-transfers", json={"phone": new_phone()}), 403, "step_up_required")


async def test_start_in_cooling_is_refused(world: World):
    owner, tenant = await fleet(world)
    world.act_as(replace(member(owner, tenant, "owner"), cooling_until=stepped()))
    refused(await world.client.post("/fleet/ownership-transfers", json={"phone": new_phone()}), 403, "cooling_period")


async def test_a_non_party_cannot_cancel(world: World):
    _, transfer_id, _ = await _start(world)
    other, other_tenant = await fleet(world)
    world.act_as(member(other, other_tenant, "owner"))
    refused(await world.client.delete(f"/fleet/ownership-transfers/{transfer_id}"), 404, "transfer_not_found")


async def test_staff_without_customers_edit_cannot_confirm(world: World):
    support = await staff_user(world, "support")
    world.act_as(staff(support, "support", step_up=True))
    refused(await world.client.post(f"/staff/ownership-transfers/{uuid4()}/confirm"), 403, "permission_denied")


async def test_the_target_reads_their_transfers_with_no_membership(world: World):
    _, transfer_id, target = await _start(world)
    world.act_as(Actor(user_id=target, kind="owner_user", session_id=uuid4(), stepped_up_until=stepped()))
    r = await world.client.get("/me/ownership-transfers")
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert [UUID(t["id"]) for t in items] == [transfer_id], r.text
    assert items[0]["to_phone"] is None and items[0]["from_phone"] is None, r.text
