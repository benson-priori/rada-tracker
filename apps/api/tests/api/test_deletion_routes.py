from uuid import UUID, uuid4

from rada.api.routers import staff_deletions
from tests.api.world import World, email_code_in, fleet, invalid, member, refused, sign_in, staff, staff_user

ME = "/me/deletion-request"
QUEUE = "/staff/deletion-requests"
ITEM = {"id", "user_id", "kind", "name", "phone", "email", "reason", "requested_at", "due_by"}


async def owner_requests(world: World, reason: str = "Moving abroad") -> tuple[UUID, UUID, dict]:
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    r = await world.client.post(ME, json={"reason": reason})
    assert r.status_code == 200, r.text
    assert r.json()["created"] is True
    return owner, tenant, r.json()["request"]


async def as_staff(world: World, role: str = "ops") -> None:
    world.act_as(staff(await staff_user(world, role), role, step_up=True))


async def test_a_request_needs_step_up_then_signs_out_every_session_and_drops_push_tokens(world, admin):
    owner, _ = await fleet(world)
    email = (await world.users.user_get(owner, owner)).email
    assert email is not None
    web = await sign_in(world, email)
    r = await world.client.post("/devices/register", json={"name": "Pixel", "platform": "android"}, headers=web)
    assert r.status_code == 200, r.text
    device = r.json()
    assert (await world.client.post("/auth/otp/send", json={"email": email})).status_code == 202
    body = {
        "email": email,
        "code": email_code_in(world.email),
        "client": "mobile",
        "device_id": device["device_id"],
        "device_secret": device["device_secret"],
    }
    r = await world.client.post("/auth/otp/verify", json=body)
    assert r.status_code == 200, r.text
    mobile = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r = await world.client.put("/me/push-token", json={"token": f"ExponentPushToken[{uuid4().hex}]"}, headers=mobile)
    assert r.status_code == 204, r.text

    refused(await world.client.post(ME, json={}, headers=web), 403, "step_up_required")
    assert (await world.client.post("/auth/step-up/send", headers=web)).status_code == 202
    r = await world.client.post(
        "/auth/step-up", json={"method": "email_code", "code": email_code_in(world.email)}, headers=web
    )
    assert r.status_code == 200, r.text

    r = await world.client.post(ME, json={"reason": "  Done with it  "}, headers=web)
    assert r.status_code == 200, r.text
    opened = r.json()
    assert opened["created"] is True
    assert opened["request"]["status"] == "open" and opened["request"]["reason"] == "Done with it"
    for auth in (web, mobile):
        assert (await world.client.get(ME, headers=auth)).status_code == 401
    count = "select count(*) from identity.push_tokens where device_id = $1"
    assert await admin.fetchval(count, UUID(device["device_id"])) == 0


async def test_repeats_return_the_open_request_until_the_ip_limit_refuses(world):
    _, _, first = await owner_requests(world)
    for _ in range(9):
        r = await world.client.post(ME, json={})
        assert r.status_code == 200, r.text
        assert r.json() == {"request": first, "created": False}
    refused(await world.client.post(ME, json={}), 429, "rate_limited")


async def test_each_member_sees_only_their_own_request(world):
    owner, tenant, mine = await owner_requests(world)
    other, other_tenant = await fleet(world)
    world.act_as(member(other, other_tenant, "owner"))
    assert (await world.client.get(ME)).json() == {"request": None}
    world.act_as(member(owner, tenant, "owner"))
    assert (await world.client.get(ME)).json() == {"request": mine}


async def test_staff_accounts_cannot_ask_and_the_body_is_strict(world):
    await as_staff(world)
    refused(await world.client.post(ME, json={}), 403, "not_mobile_user")
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    invalid(await world.client.post(ME, json={"reason": "x" * 201}), "body.reason", "string_too_long")
    invalid(await world.client.post(ME, json={"reason": ""}), "body.reason", "string_too_short")
    invalid(await world.client.post(ME, json={"status": "completed"}), "body.status", "extra_forbidden")
    assert (await world.client.get(ME)).json() == {"request": None}


async def test_the_queue_and_answers_need_staff_permissions(world):
    _, _, req = await owner_requests(world)
    complete, decline = f"{QUEUE}/{req['id']}/complete", f"{QUEUE}/{req['id']}/decline"
    refused(await world.client.get(QUEUE), 403, "permission_denied")
    refused(await world.client.post(complete), 403, "permission_denied")
    for role in ("finance", "support"):
        await as_staff(world, role)
        assert (await world.client.get(QUEUE)).status_code == 200
        refused(await world.client.post(complete), 403, "permission_denied")
        refused(await world.client.post(decline, json={"reason": "No"}), 403, "permission_denied")
    world.act_as(staff(await staff_user(world, "ops"), "ops"))
    refused(await world.client.post(complete), 403, "step_up_required")


async def test_completing_and_declining_follow_the_request_state(world, admin):
    _, _, done = await owner_requests(world)
    _, tenant, kept = await owner_requests(world)
    other, _ = await fleet(world)
    await admin.execute(
        "insert into tenancy.memberships(tenant_id, user_id, role) values ($1, $2, 'manager')", tenant, other
    )
    await as_staff(world)

    r = await world.client.post(f"{QUEUE}/{done['id']}/complete")
    assert r.status_code == 200, r.text
    assert r.json()["id"] == done["id"] and r.json()["status"] == "completed"
    for path, body in (("complete", None), ("decline", {"reason": "Too late"})):
        refused(await world.client.post(f"{QUEUE}/{done['id']}/{path}", json=body), 409, "deletion_request_state")
        refused(await world.client.post(f"{QUEUE}/{uuid4()}/{path}", json=body), 404, "deletion_request_not_found")
    invalid(await world.client.post(f"{QUEUE}/not-a-uuid/complete"), "path.request_id", "uuid_parsing")

    decline = f"{QUEUE}/{kept['id']}/decline"
    refused(await world.client.post(f"{QUEUE}/{kept['id']}/complete"), 409, "sole_owner")
    invalid(await world.client.post(decline, json={}), "body.reason", "missing")
    invalid(
        await world.client.post(decline, json={"reason": "No", "status": "completed"}), "body.status", "extra_forbidden"
    )
    invalid(await world.client.post(decline, json={"reason": "   "}), "body.reason", "string_too_short")
    r = await world.client.post(decline, json={"reason": "Hand the fleet over first"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "declined"


async def test_the_queue_pages_by_request_time_and_id(world, monkeypatch):
    a = (await owner_requests(world))[2]
    b = (await owner_requests(world))[2]
    c = (await owner_requests(world))[2]
    monkeypatch.setattr(staff_deletions, "QUEUE_PAGE", 2)
    await as_staff(world, "support")

    r = await world.client.get(QUEUE, params={"after_requested_at": a["requested_at"], "after_id": str(UUID(int=0))})
    assert r.status_code == 200, r.text
    page = r.json()
    assert [i["id"] for i in page["items"]] == [a["id"], b["id"]]
    assert page["next"] == {"requested_at": b["requested_at"], "id": b["id"]}
    item = page["items"][0]
    assert set(item) == ITEM
    assert (item["reason"], item["requested_at"], item["due_by"]) == ("Moving abroad", a["requested_at"], a["due_by"])

    r = await world.client.get(
        QUEUE, params={"after_requested_at": page["next"]["requested_at"], "after_id": page["next"]["id"]}
    )
    page = r.json()
    assert [i["id"] for i in page["items"]] == [c["id"]] and page["next"] is None
