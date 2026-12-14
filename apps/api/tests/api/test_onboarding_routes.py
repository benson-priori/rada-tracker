"""Staff onboarding and team routes through `create_app` against the published procedures. One flow signs in for
real (OTP and step-up through the fake SMS gateways); the rest put a seeded actor in place of the bearer token, so
each gate and each procedure refusal is seen as the client sees it. Runs against the local throwaway database
only."""

import asyncio
from uuid import uuid4

import pytest

from rada.api.routers import team
from rada.identity import invites
from rada.identity.actor import Actor
from rada.identity.testing import FakeSms
from tests.api.world import (
    BOOTSTRAP,
    email_code_in,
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


async def test_staff_onboard_an_owner_who_signs_in_and_brings_a_member_into_the_fleet(world, admin):
    world.act_as(staff(BOOTSTRAP, "super"))
    phone = new_phone()
    email = new_email()
    r = await world.client.post(
        "/staff/users", json={"kind": "owner_user", "phone": phone, "email": email, "name": "Amina Owner"}
    )
    assert r.status_code == 201, r.text
    assert r.json()["kind"] == "owner_user" and "hash" not in r.text and "secret" not in r.text
    owner = r.json()["id"]
    r = await world.client.post("/staff/fleets", json={"kind": "owner", "name": "Amina Fleet", "owner_user_id": owner})
    assert r.status_code == 201, r.text
    tenant = r.json()["id"]
    world.act_as(None)

    auth = {**await sign_in(world, email), "X-Rada-Tenant": tenant}
    r = await world.client.get("/team/members", headers=auth)
    assert [(m["user_id"], m["role"]) for m in r.json()["items"]] == [(owner, "owner")]

    invitee = new_phone()
    r = await world.client.post("/team/invites", json={"phone": invitee, "role": "viewer"}, headers=auth)
    refused(r, 403, "step_up_required")
    assert (await world.client.post("/auth/step-up/send", headers=auth)).status_code == 202
    r = await world.client.post(
        "/auth/step-up", json={"method": "email_code", "code": email_code_in(world.email)}, headers=auth
    )
    assert r.status_code == 200, r.text

    r = await world.client.post("/team/invites", json={"phone": invitee, "role": "viewer"}, headers=auth)
    assert r.status_code == 201, r.text
    assert r.json()["sms"] == "sent" and r.json()["invite"]["phone"] == invitee
    sent = world.notice.sent[-1]
    assert sent["to"] == invitee and "Amina Owner invited you to Amina Fleet as viewer" in sent["body"]
    token = sent["body"].split("/invite#")[1].split(" ")[0]
    assert token not in r.text
    r = await world.client.get("/team/invites", headers=auth)
    assert [i["phone"] for i in r.json()["items"]] == [invitee]

    invitee_email = new_email()
    await admin.execute("update identity.users set email = $1 where phone = $2", invitee_email, invitee)
    joiner = await sign_in(world, invitee_email)
    r = await world.client.post("/invites/accept", json={"token": token}, headers=joiner)
    assert r.status_code == 200, r.text
    assert r.json() == {"tenant_id": tenant, "role": "viewer", "vehicle_scope": None}
    refused(await world.client.post("/invites/accept", json={"token": token}, headers=joiner), 404, "invite_not_found")

    r = await world.client.get("/team/members", headers=auth)
    items = r.json()["items"]
    assert [m["role"] for m in items] == ["owner", "viewer"]
    assert [m["phone"] for m in items] == [phone, invitee]
    joined = items[1]["user_id"]
    assert (await world.client.delete(f"/team/members/{joined}", headers=auth)).status_code == 204
    refused(await world.client.delete(f"/team/members/{joined}", headers=auth), 404, "not_found")


async def test_staff_routes_gate_on_staff_and_step_up_where_the_policy_says(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    refused(await world.client.get("/staff/users"), 403, "permission_denied")
    refused(await world.client.get("/staff/fleets"), 403, "permission_denied")

    ops = await staff_user(world, "ops")
    world.act_as(staff(ops, "ops"))
    r = await world.client.post("/staff/users", json={"kind": "owner_user", "phone": new_phone(), "name": "No Step"})
    assert r.status_code == 201, r.text
    tech = {"kind": "technician", "phone": new_phone(), "name": "Wanjiku Tech", "role": "in_house"}
    refused(await world.client.post("/staff/users", json=tech), 403, "step_up_required")

    world.act_as(staff(ops, "ops", step_up=True))
    r = await world.client.post("/staff/users", json=tech)
    assert r.status_code == 201, r.text
    tech_id = r.json()["id"]
    r = await world.client.get("/staff/users", params={"kind": "technician", "q": tech["phone"]})
    assert [u["id"] for u in r.json()["items"]] == [tech_id]
    assert r.json()["total"] == 1
    r = await world.client.get("/staff/users", params={"kind": "technician", "q": tech["phone"], "offset": 1})
    assert (r.json()["items"], r.json()["total"]) == ([], 1)
    boss = {"kind": "staff", "email": new_email(), "name": "Not Allowed", "role": "super"}
    refused(await world.client.post("/staff/users", json=boss), 403, "permission_denied")

    world.act_as(staff(ops, "ops"))
    refused(
        await world.client.post(f"/staff/users/{tech_id}/status", json={"status": "disabled"}), 403, "step_up_required"
    )
    world.act_as(staff(ops, "ops", step_up=True))
    assert (await world.client.post(f"/staff/users/{tech_id}/status", json={"status": "disabled"})).status_code == 204
    assert (await world.client.get(f"/staff/users/{tech_id}")).json()["status"] == "disabled"
    refused(await world.client.get(f"/staff/users/{uuid4()}"), 404, "user_unknown")

    finance = await staff_user(world, "finance")
    world.act_as(staff(finance, "finance", step_up=True))
    body = {"kind": "owner", "name": "Finance Fleet", "owner_user_id": str(owner)}
    refused(await world.client.post("/staff/fleets", json=body), 403, "permission_denied")
    refused(
        await world.client.post(f"/staff/fleets/{tenant}/status", json={"status": "suspended"}),
        403,
        "permission_denied",
    )
    assert (await world.client.get(f"/staff/fleets/{tenant}")).json()["status"] == "active"

    world.act_as(staff(ops, "ops"))
    whole = (await world.client.get("/staff/fleets", params={"limit": 1})).json()
    assert len(whole["items"]) == 1
    assert whole["total"] >= 1
    r = await world.client.get("/staff/fleets", params={"limit": 1, "offset": whole["total"]})
    assert (r.json()["items"], r.json()["total"]) == ([], whole["total"])
    suspend = {"status": "suspended"}
    refused(await world.client.post(f"/staff/fleets/{tenant}/status", json=suspend), 403, "step_up_required")
    edit = {"name": "Renamed Fleet", "owner_name": "New Owner", "owner_email": "Owner@Example.com"}
    refused(await world.client.patch(f"/staff/fleets/{tenant}", json=edit), 403, "step_up_required")
    world.act_as(staff(ops, "ops", step_up=True))
    assert (await world.client.patch(f"/staff/fleets/{tenant}", json=edit)).json()["name"] == "Renamed Fleet"
    assert (await world.client.post(f"/staff/fleets/{tenant}/status", json=suspend)).status_code == 204
    assert (await world.client.get(f"/staff/fleets/{tenant}")).json()["status"] == "suspended"


@pytest.mark.parametrize(
    ("path", "body", "field", "kind"),
    [
        (
            "/staff/users",
            {"kind": "owner_user", "phone": "+254712000999", "name": "X", "status": "disabled"},
            "body.status",
            "extra_forbidden",
        ),
        (
            "/staff/users",
            {"kind": "owner_user", "phone": "+254712000999", "name": "X", "id": str(uuid4())},
            "body.id",
            "extra_forbidden",
        ),
        ("/staff/users", {"kind": "root", "phone": "+254712000999", "name": "X"}, "body.kind", "literal_error"),
        (
            "/staff/fleets",
            {"kind": "owner", "name": "F", "owner_user_id": str(uuid4()), "status": "active"},
            "body.status",
            "extra_forbidden",
        ),
    ],
    ids=["status", "id", "unknown-kind", "fleet-status"],
)
async def test_a_field_the_route_does_not_name_is_refused(world, path, body, field, kind):
    world.act_as(staff(BOOTSTRAP, "super", step_up=True))
    invalid(await world.client.post(path, json=body), field, kind)


async def test_staff_lists_refuse_a_limit_out_of_range(world):
    world.act_as(staff(BOOTSTRAP, "super"))
    for params in ({"limit": 0}, {"limit": 501}, {"q": "k" * 121}):
        for path in ("/staff/users", "/staff/fleets"):
            r = await world.client.get(path, params=params)
            refused(r, 400, "invalid")
            assert [f["path"] for f in r.json()["error"]["fields"]] == [f"query.{next(iter(params))}"]


async def test_a_team_route_reaches_only_the_actors_own_fleet(world):
    owner_a, a = await fleet(world)
    owner_b, b = await fleet(world)
    world.act_as(member(owner_b, b, "owner"))
    r = await world.client.post("/team/invites", json={"phone": new_phone(), "role": "viewer"})
    invite_b = r.json()["invite"]["id"]

    world.act_as(member(owner_a, a, "owner"))
    refused(await world.client.delete(f"/team/invites/{invite_b}"), 404, "not_found")
    refused(await world.client.delete(f"/team/members/{owner_b}"), 404, "not_found")
    body = {"role": "viewer", "vehicle_scope": None}
    refused(await world.client.put(f"/team/members/{owner_b}", json=body), 404, "member_not_found")
    assert [i["id"] for i in (await world.client.get("/team/invites")).json()["items"]] == []

    world.act_as(member(owner_a, b, "owner"))
    refused(await world.client.get("/team/members"), 403, "not_a_member")
    refused(
        await world.client.post("/team/invites", json={"phone": new_phone(), "role": "viewer"}), 403, "not_a_member"
    )

    world.act_as(member(owner_b, b, "owner"))
    assert [i["id"] for i in (await world.client.get("/team/invites")).json()["items"]] == [invite_b]


async def test_team_management_is_the_owners_and_the_owner_row_is_fixed(world):
    owner, tenant = await fleet(world)
    manager = await world.users.user_create(BOOTSTRAP, "owner_user", new_phone(), None, "A Manager", None)
    world.act_as(member(manager, tenant, "manager"))
    refused(
        await world.client.post("/team/invites", json={"phone": new_phone(), "role": "viewer"}),
        403,
        "permission_denied",
    )
    refused(await world.client.get("/team/invites"), 403, "permission_denied")
    refused(await world.client.delete(f"/team/members/{owner}"), 403, "permission_denied")

    world.act_as(member(owner, tenant, "owner"))
    refused(
        await world.client.put(f"/team/members/{owner}", json={"role": "viewer", "vehicle_scope": None}),
        409,
        "owner_immutable",
    )
    for body, field, kind in (
        ({"role": "viewer"}, "body.vehicle_scope", "missing"),
        ({"role": "viewer", "vehicle_scope": []}, "body.vehicle_scope", "too_short"),
        ({"role": "owner", "vehicle_scope": None}, "body.role", "literal_error"),
    ):
        invalid(await world.client.put(f"/team/members/{owner}", json=body), field, kind)
    r = await world.client.post(
        "/team/invites", json={"phone": new_phone(), "role": "manager", "vehicle_scope": ["kdm 295m"]}
    )
    assert r.status_code == 201, r.text
    assert r.json()["invite"]["vehicle_scope"] == ["KDM 295M"]

    world.act_as(member(owner, tenant, "owner", step_up=False))
    assert (await world.client.delete(f"/team/invites/{r.json()['invite']['id']}")).status_code == 204


async def test_a_viewer_sees_who_is_in_the_team_but_not_their_numbers(world):
    owner, tenant = await fleet(world)
    phone = new_phone()
    viewer = await world.users.user_create(BOOTSTRAP, "owner_user", phone, None, "A Viewer", None)
    world.act_as(member(owner, tenant, "owner"))
    r = await world.client.post("/team/invites", json={"phone": phone, "role": "viewer"})
    assert r.status_code == 201, r.text
    token = world.notice.sent[-1]["body"].split("/invite#")[1].split(" ")[0]
    world.act_as(Actor(user_id=viewer, kind="owner_user", session_id=uuid4()))
    assert (await world.client.post("/invites/accept", json={"token": token})).status_code == 200
    world.act_as(member(viewer, tenant, "viewer"))
    r = await world.client.get("/team/members")
    assert r.status_code == 200, r.text
    assert [(m["user_id"], m["phone"]) for m in r.json()["items"]] == [(str(owner), None), (str(viewer), None)]


class SlowSms(FakeSms):
    async def send(self, to_e164: str, body: str, idempotency_key: str):
        await asyncio.sleep(0.3)
        return await super().send(to_e164, body, idempotency_key)


async def test_a_slow_invite_sms_answers_pending_and_still_goes(world, monkeypatch):
    monkeypatch.setattr(team.INVITE_SMS, "wait_s", 0.05)
    slow = SlowSms()
    world.app.state.services.invites.sms = slow
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    phone = new_phone()
    r = await world.client.post("/team/invites", json={"phone": phone, "role": "viewer"})
    assert r.status_code == 201, r.text
    assert r.json()["sms"] == "pending" and slow.sent == []
    await asyncio.gather(*team.INVITE_SMS.sending)
    assert [m["to"] for m in slow.sent] == [phone]


async def test_a_pending_invite_sms_that_fails_later_is_logged(world, monkeypatch, caplog):
    async def fails_late(*_args, **_kwargs):
        await asyncio.sleep(0.3)
        raise RuntimeError("alert write failed")

    monkeypatch.setattr(team.INVITE_SMS, "wait_s", 0.05)
    monkeypatch.setattr(invites, "deliver", fails_late)
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    r = await world.client.post("/team/invites", json={"phone": new_phone(), "role": "viewer"})
    assert r.status_code == 201 and r.json()["sms"] == "pending", r.text
    await asyncio.gather(*team.INVITE_SMS.sending, return_exceptions=True)
    [failed] = [rec for rec in caplog.records if rec.getMessage().startswith("invite_sms_failed")]
    assert failed.getMessage() == f"invite_sms_failed invite={r.json()['invite']['id']}" and failed.exc_info


async def test_a_malformed_invite_token_gets_the_same_answer_as_an_unknown_one(world):
    owner, tenant = await fleet(world)
    stranger = await world.users.user_create(BOOTSTRAP, "owner_user", new_phone(), None, "Someone", None)
    world.act_as(Actor(user_id=stranger, kind="owner_user", session_id=uuid4()))
    answers = [
        (r.status_code, r.json()["error"]["code"])
        for r in [
            await world.client.post("/invites/accept", json={"token": "A" * 22}),
            await world.client.post("/invites/accept", json={"token": "not a token"}),
            await world.client.post("/invites/accept", json={"token": "x"}),
        ]
    ]
    assert answers == [(404, "invite_not_found")] * 3


async def test_staff_grant_a_staff_user_the_owner_kind_so_one_account_uses_both_apps(world):
    tester = await staff_user(world, "ops")
    path = f"/staff/users/{tester}/roles"
    boss = await staff_user(world, "super")

    world.act_as(staff(boss, "super"))
    refused(await world.client.post(path, json={"kind": "owner_user"}), 403, "step_up_required")

    world.act_as(staff(boss, "super", step_up=True))
    refused(await world.client.post(path, json={"kind": "owner_user"}), 400, "phone_invalid")
    assert (
        await world.client.put(f"/staff/users/{tester}/alert-phone", json={"phone": new_phone()})
    ).status_code == 204
    refused(await world.client.post(path, json={"kind": "owner_user", "role": "ops"}), 400, "role_invalid")
    r = await world.client.post(path, json={"kind": "owner_user"})
    assert r.status_code == 204, r.text
    assert sorted((await world.client.get(f"/staff/users/{tester}")).json()["kinds"]) == ["owner_user", "staff"]
    refused(await world.client.post(path, json={"kind": "owner_user"}), 409, "role_held")
    refused(await world.client.post(path, json={"kind": "staff", "role": "finance"}), 409, "role_held")
    assert (await world.client.post(path, json={"kind": "root"})).status_code == 400


async def test_granting_staff_needs_staff_manage(world):
    owner, _ = await fleet(world)
    ops = await staff_user(world, "ops")
    world.act_as(staff(ops, "ops", step_up=True))
    refused(
        await world.client.post(f"/staff/users/{owner}/roles", json={"kind": "staff", "role": "super"}),
        403,
        "permission_denied",
    )


async def test_staff_role_and_alert_phone_need_step_up_and_staff_manage(world):
    target = await staff_user(world, "support")
    changes = [
        (f"/staff/users/{target}/role", {"role": "finance"}),
        (f"/staff/users/{target}/alert-phone", {"phone": new_phone()}),
    ]

    ops = await staff_user(world, "ops")
    world.act_as(staff(ops, "ops", step_up=True))
    for path, body in changes:
        refused(await world.client.put(path, json=body), 403, "permission_denied")

    boss = await staff_user(world, "super")
    world.act_as(staff(boss, "super"))
    for path, body in changes:
        refused(await world.client.put(path, json=body), 403, "step_up_required")

    world.act_as(staff(boss, "super", step_up=True))
    assert (await world.client.put(changes[0][0], json=changes[0][1])).status_code == 204
    assert (await world.client.get(f"/staff/users/{target}")).json()["role"] == "finance"
    assert (await world.client.put(changes[1][0], json=changes[1][1])).status_code == 204
    assert (await world.client.get(f"/staff/users/{target}")).json()["phone"] == changes[1][1]["phone"]
    assert (await world.client.put(changes[0][0], json={"role": "root"})).status_code == 400
