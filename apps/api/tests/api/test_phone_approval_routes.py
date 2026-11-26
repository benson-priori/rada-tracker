"""The office approves a technician's replacement phone through `create_app` against the published procedures. The
technician signs in and registers for real, so the waiting phone is the one `POST /devices/register` stored and the
sign-in after approval is the one the app makes; staff are seeded actors, so each gate is seen as the client sees
it. Runs against the local throwaway database only."""

import asyncio
from uuid import UUID, uuid4

import pytest

from rada.adapters.sms.port import SmsPermanent, SmsTemporary
from rada.api.routers import staff_phones
from rada.identity.testing import FakeSms
from tests.api.world import (
    BOOTSTRAP,
    World,
    email_code_in,
    fleet,
    member,
    new_email,
    new_phone,
    refused,
    sign_in,
    staff,
    staff_user,
)

PHONES = "/staff/technician-phones"
PENDING = f"{PHONES}/pending"
COUNT = f"{PENDING}/count"
APPROVED_SMS = (
    "Rada: the office approved your new phone. Open the Rada app on it and request a sign-in code. "
    "Your old phone is signed out."
)


def approve(device: str) -> str:
    return f"{PHONES}/{device}/approve"


def decline(device: str) -> str:
    return f"{PHONES}/{device}/decline"


async def technician(world: World) -> tuple[UUID, str, str]:
    phone, email = new_phone(), new_email()
    uid = await world.users.user_create(BOOTSTRAP, "technician", phone, email, "Otieno Fundi", "in_house")
    return uid, phone, email


async def register(world: World, auth: dict[str, str], name: str) -> dict:
    r = await world.client.post("/devices/register", json={"name": name, "platform": "android"}, headers=auth)
    assert r.status_code == 200, r.text
    return r.json()


async def mobile_sign_in(world: World, email: str, device: dict):
    assert (await world.client.post("/auth/otp/send", json={"email": email})).status_code == 202
    body = {
        "email": email,
        "code": email_code_in(world.email),
        "client": "mobile",
        "device_id": device["device_id"],
        "device_secret": device["device_secret"],
    }
    return await world.client.post("/auth/otp/verify", json=body)


async def test_the_office_approves_a_replacement_phone_and_the_technician_signs_in_on_it(world, monkeypatch):
    notices = world.app.state.services.phone_approved
    sends, real_send = [], notices.send

    async def counted(user_id, device_id):
        sends.append((user_id, device_id))
        return await real_send(user_id, device_id)

    monkeypatch.setattr(notices, "send", counted)
    tech, phone, email = await technician(world)
    auth = await sign_in(world, email)
    old = await register(world, auth, "Old Android")
    new = await register(world, auth, "New Android")
    assert (old["status"], new["status"]) == ("active", "pending")
    refused(await mobile_sign_in(world, email, new), 401, "phone_pending")

    ops = await staff_user(world, "ops")
    world.act_as(staff(ops, "ops"))
    r = await world.client.get(PENDING, params={"user_id": str(tech)})
    assert r.status_code == 200, r.text
    assert r.json()["total"] == 1
    (item,) = r.json()["items"]
    assert item == {
        "device_id": new["device_id"],
        "user_id": str(tech),
        "name": "New Android",
        "platform": "android",
        "created_at": item["created_at"],
        "technician_name": "Otieno Fundi",
        "technician_phone": phone,
        "technician_status": "active",
    }
    assert new["device_secret"] not in r.text and "hash" not in r.text and "secret" not in r.text
    everyone = (await world.client.get(PENDING)).json()
    assert new["device_id"] in {i["device_id"] for i in everyone["items"]}
    assert old["device_id"] not in {i["device_id"] for i in everyone["items"]}

    refused(await world.client.post(approve(new["device_id"]), json={"user_id": str(tech)}), 403, "step_up_required")
    world.act_as(staff(ops, "ops", step_up=True))
    r = await world.client.post(approve(new["device_id"]), json={"user_id": str(tech)})
    assert r.status_code == 200, r.text
    approved = r.json()
    assert approved["changed"] is True and approved["sms"] == "sent"
    assert approved["phone"]["status"] == "active" and approved["phone"]["approved_at"] is not None
    assert set(approved["phone"]) == {"device_id", "user_id", "name", "platform", "status", "created_at", "approved_at"}
    assert (await world.client.get(PENDING, params={"user_id": str(tech)})).json() == {"items": [], "total": 0}
    told = [{"to": phone, "body": APPROVED_SMS, "key": f"phone_approved:{new['device_id']}"}]
    assert [m for m in world.notice.sent if m["to"] == phone] == told
    assert APPROVED_SMS not in {m["body"] for m in world.otp.sent}, "a notice never spends the sign-in reserve"

    again = await world.client.post(approve(new["device_id"]), json={"user_id": str(tech)})
    assert again.status_code == 200, again.text
    assert again.json() == {**approved, "changed": False, "sms": "not_sent"}
    refused(await world.client.post(approve(old["device_id"]), json={"user_id": str(tech)}), 409, "phone_not_pending")
    assert sends == [(tech, UUID(new["device_id"]))], "a repeat or a refusal texts nobody"

    world.act_as(staff(BOOTSTRAP, "super"))
    r = await world.client.get("/staff/audit", params={"actor": str(ops), "what": "identity.device_approved"})
    assert [e["meta"] for e in r.json()["items"]] == [
        {"user_id": str(tech), "device_id": new["device_id"], "locked": [old["device_id"]]}
    ]
    r = await world.client.get("/staff/audit", params={"actor": str(ops), "what": "users.viewed"})
    assert r.status_code == 200, r.text
    assert r.json()["items"] == []

    world.act_as(None)
    r = await mobile_sign_in(world, email, new)
    assert r.status_code == 200, r.text
    assert r.json()["kind"] == "mobile"


async def waiting_phone(world: World) -> tuple[UUID, dict]:
    tech, _, email = await technician(world)
    auth = await sign_in(world, email)
    await register(world, auth, "Old Android")
    new = await register(world, auth, "New Android")
    ops = await staff_user(world, "ops")
    world.act_as(staff(ops, "ops", step_up=True))
    return tech, new


@pytest.mark.parametrize(
    "error, sms", [(SmsTemporary("down"), "provider_unavailable"), (SmsPermanent("blacklisted"), "undeliverable")]
)
async def test_an_sms_that_does_not_go_is_said_in_the_answer_and_the_approval_holds(world, error, sms):
    world.app.state.services.phone_approved.sms = FakeSms(fail=error)
    tech, new = await waiting_phone(world)

    r = await world.client.post(approve(new["device_id"]), json={"user_id": str(tech)})
    assert r.status_code == 200, r.text
    assert (r.json()["changed"], r.json()["sms"], r.json()["phone"]["status"]) == (True, sms, "active")


class SlowSms(FakeSms):
    async def send(self, to_e164: str, body: str, idempotency_key: str):
        await asyncio.sleep(0.3)
        return await super().send(to_e164, body, idempotency_key)


async def test_a_slow_sms_answers_pending_and_still_goes(world, monkeypatch):
    monkeypatch.setattr(staff_phones.APPROVED_SMS, "wait_s", 0.05)
    slow = SlowSms()
    world.app.state.services.phone_approved.sms = slow
    tech, new = await waiting_phone(world)

    r = await world.client.post(approve(new["device_id"]), json={"user_id": str(tech)})
    assert r.status_code == 200, r.text
    assert r.json()["sms"] == "pending" and slow.sent == []
    await asyncio.gather(*staff_phones.APPROVED_SMS.sending)
    assert [m["key"] for m in slow.sent] == [f"phone_approved:{new['device_id']}"]


async def test_the_office_declines_a_waiting_phone_and_the_count_follows(world):
    tech, phone, email = await technician(world)
    auth = await sign_in(world, email)
    old = await register(world, auth, "Old Android")
    stranger = await register(world, auth, "Stranger Android")
    body = {"user_id": str(tech)}
    ops = await staff_user(world, "ops")
    world.act_as(staff(ops, "ops"))
    before = (await world.client.get(COUNT)).json()
    assert set(before) == {"total"} and before["total"] == (await world.client.get(PENDING)).json()["total"] >= 1
    refused(await world.client.post(decline(stranger["device_id"]), json=body), 403, "step_up_required")

    world.act_as(staff(ops, "ops", step_up=True))
    r = await world.client.post(decline(stranger["device_id"]), json=body)
    assert r.status_code == 200, r.text
    declined = r.json()
    assert set(declined) == {"phone", "changed"} and declined["changed"] is True
    assert declined["phone"]["status"] == "locked"
    assert (await world.client.get(COUNT)).json() == {"total": before["total"] - 1}
    again = await world.client.post(decline(stranger["device_id"]), json=body)
    assert again.status_code == 200 and again.json() == {**declined, "changed": False}
    refused(await world.client.post(decline(old["device_id"]), json=body), 409, "phone_not_pending")
    refused(await world.client.post(approve(stranger["device_id"]), json=body), 409, "phone_not_pending")
    assert [m for m in world.notice.sent if m["to"] == phone] == [], "a decline texts nobody"

    world.act_as(staff(BOOTSTRAP, "super"))
    r = await world.client.get("/staff/audit", params={"actor": str(ops), "what": "identity.device_declined"})
    assert [e["meta"] for e in r.json()["items"]] == [{"user_id": str(tech), "device_id": stranger["device_id"]}]

    world.act_as(None)
    refused(await mobile_sign_in(world, email, stranger), 401, "phone_locked")
    r = await mobile_sign_in(world, email, old)
    assert r.status_code == 200, r.text


async def test_approving_one_waiting_phone_retires_the_others(world):
    tech, _, email = await technician(world)
    auth = await sign_in(world, email)
    await register(world, auth, "Old Android")
    new = await register(world, auth, "New Android")
    stale = await register(world, auth, "Reinstalled Android")
    body = {"user_id": str(tech)}
    ops = await staff_user(world, "ops")
    world.act_as(staff(ops, "ops", step_up=True))

    assert (await world.client.post(approve(new["device_id"]), json=body)).status_code == 200
    assert (await world.client.get(PENDING, params=body)).json() == {"items": [], "total": 0}
    refused(await world.client.post(approve(stale["device_id"]), json=body), 409, "phone_not_pending")


async def test_a_disabled_technicians_phone_is_refused_but_can_be_declined(world):
    tech, new = await waiting_phone(world)
    await world.users.user_set_status(BOOTSTRAP, tech, "disabled")
    body = {"user_id": str(tech)}

    (item,) = (await world.client.get(PENDING, params=body)).json()["items"]
    assert item["technician_status"] == "disabled"
    refused(await world.client.post(approve(new["device_id"]), json=body), 409, "technician_disabled")
    r = await world.client.post(decline(new["device_id"]), json=body)
    assert r.status_code == 200 and r.json()["changed"] is True
    assert (await world.client.get(PENDING, params=body)).json() == {"items": [], "total": 0}


async def test_approval_answers_404_for_a_phone_of_another_technician_or_none_at_all(world):
    tech, _, email = await technician(world)
    other, _, _ = await technician(world)
    auth = await sign_in(world, email)
    await register(world, auth, "Old Android")
    new = await register(world, auth, "New Android")
    ops = await staff_user(world, "ops")
    world.act_as(staff(ops, "ops", step_up=True))

    for device, user in ((new["device_id"], other), (new["device_id"], uuid4()), (str(uuid4()), tech)):
        for path in (approve(device), decline(device)):
            refused(await world.client.post(path, json={"user_id": str(user)}), 404, "phone_unknown")
    r = await world.client.get(PENDING, params={"user_id": str(tech)})
    assert [i["device_id"] for i in r.json()["items"]] == [new["device_id"]]


async def test_only_technician_editors_approve_and_fleet_members_see_nothing(world):
    tech, _, email = await technician(world)
    auth = await sign_in(world, email)
    await register(world, auth, "Old Android")
    new = await register(world, auth, "New Android")
    body = {"user_id": str(tech)}

    support = await staff_user(world, "support")
    world.act_as(staff(support, "support", step_up=True))
    assert [i["device_id"] for i in (await world.client.get(PENDING, params=body)).json()["items"]] == [
        new["device_id"]
    ]
    assert (await world.client.get(COUNT)).status_code == 200
    for path in (approve(new["device_id"]), decline(new["device_id"])):
        refused(await world.client.post(path, json=body), 403, "permission_denied")

    finance = await staff_user(world, "finance")
    owner, tenant = await fleet(world)
    for who in (staff(finance, "finance", step_up=True), member(owner, tenant, "owner")):
        world.act_as(who)
        for read in (PENDING, COUNT):
            refused(await world.client.get(read), 403, "permission_denied")
        for path in (approve(new["device_id"]), decline(new["device_id"])):
            refused(await world.client.post(path, json=body), 403, "permission_denied")

    world.act_as(None)
    for read in (PENDING, COUNT):
        refused(await world.client.get(read, headers=auth), 403, "permission_denied")
    for path in (approve(new["device_id"]), decline(new["device_id"])):
        refused(await world.client.post(path, json=body, headers=auth), 403, "permission_denied")

    world.act_as(staff(BOOTSTRAP, "super"))
    r = await world.client.get(PENDING, params=body)
    assert [i["device_id"] for i in r.json()["items"]] == [new["device_id"]]


async def test_the_approval_and_decline_bodies_name_only_the_technician(world):
    ops = await staff_user(world, "ops")
    world.act_as(staff(ops, "ops", step_up=True))
    device = str(uuid4())
    for decide in (approve, decline):
        r = await world.client.post(decide(device), json={"user_id": str(uuid4()), "status": "active"})
        refused(r, 400, "invalid")
        refused(await world.client.post(decide(device), json={}), 400, "invalid")
        refused(await world.client.post(decide("not-a-uuid"), json={"user_id": str(uuid4())}), 400, "invalid")
    refused(await world.client.get(PENDING, params={"user_id": "nope"}), 400, "invalid")
