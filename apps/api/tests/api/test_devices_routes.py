"""Staff tracker routes through `create_app` against the published procedures, with a seeded actor in place of the
bearer token: ops' round trip from stock to a cleared quarantine, the masked command list, each gate (a fleet owner,
staff without the inventory permissions, a read-only role, no session) and each refused input as the client sees
it. The inventory rules themselves are pgTAP's (`db/tests/devices`)."""

import random
from uuid import uuid4

from rada.devices.admin import DeviceAdmin
from tests.api.test_fleet_routes import added
from tests.api.world import BOOTSTRAP, fleet, invalid, member, refused, staff, staff_user
from tests.core.test_db_errors import luhn_imei

DEVICES = "/staff/devices"


def new_imei() -> str:
    return luhn_imei(f"35209309{random.randint(0, 999999):06d}")


def new_iccid() -> str:
    return f"8925402{random.randint(0, 10**12 - 1):012d}"


async def stocked(world) -> str:
    world.act_as(staff(BOOTSTRAP, "super"))
    imei = new_imei()
    r = await world.client.post(DEVICES, json={"imei": imei, "model": "FMB140"})
    assert r.status_code == 201, r.text
    return imei


async def assigned(world, tenant) -> str:
    """A tracker the office stocked and assigned to the fleet, ready for its owner to link."""
    imei = await stocked(world)
    r = await world.client.post(f"{DEVICES}/{imei}/assign", json={"tenant_id": str(tenant)})
    assert r.status_code == 200, r.text
    return imei


async def test_ops_stock_a_tracker_find_it_commission_it_and_clear_its_quarantine_behind_a_step_up(world, listener_db):
    ops = await staff_user(world, "ops")
    world.act_as(staff(ops, "ops"))
    imei, sim, swapped = new_imei(), new_iccid(), new_iccid()
    r = await world.client.post(DEVICES, json={"imei": imei, "model": "FMB140", "sim_iccid": sim, "plate": "kda 123a"})
    assert r.status_code == 201, r.text
    d = r.json()
    assert (d["imei"], d["status"], d["sim_iccid"], d["plate"]) == (imei, "stock", sim, "KDA 123A")
    assert (d["tenant_id"], d["quarantined"], d["sim_matches"], d["commissioned_at"]) == (None, False, None, None)

    r = await world.client.get(DEVICES, params={"imei": imei[:12], "status": "stock", "plate": "KDA"})
    assert [x["imei"] for x in r.json()["items"]] == [imei]
    r = await world.client.get(DEVICES, params={"q": imei[-9:], "offset": 1})
    assert (r.json()["items"], r.json()["total"]) == ([], 1)
    r = await world.client.get(DEVICES, params={"tenant_id": str(uuid4())})
    assert r.status_code == 200 and r.json() == {"items": [], "total": 0}

    assert (await world.client.post(f"{DEVICES}/{imei}/commissioned")).status_code == 204
    assert (await world.client.get(f"{DEVICES}/{imei}")).json()["commissioned_at"] is not None

    await listener_db.call_value("devices.attest_sim", imei, swapped)
    d = (await world.client.get(f"{DEVICES}/{imei}")).json()
    assert (d["quarantined"], d["attested_iccid"], d["sim_matches"]) == (False, swapped, False)
    clear = f"{DEVICES}/{imei}/quarantine/clear"
    seen = {"accept_iccid": True, "expected_iccid": swapped}
    refused(await world.client.post(clear, json=seen), 403, "step_up_required")
    world.act_as(staff(ops, "ops", step_up=True))
    stale = {"accept_iccid": True, "expected_iccid": sim}
    refused(await world.client.post(clear, json=stale), 409, "attestation_changed")
    assert (await world.client.get(f"{DEVICES}/{imei}")).json()["sim_iccid"] == sim
    assert (await world.client.post(clear, json=seen)).status_code == 204
    d = (await world.client.get(f"{DEVICES}/{imei}")).json()
    assert (d["quarantined"], d["sim_iccid"], d["sim_matches"]) == (False, swapped, True)


async def test_ops_assign_a_stocked_tracker_to_a_fleet_whose_owner_then_links_it(world):
    owner, tenant = await fleet(world)
    ops = await staff_user(world, "ops")
    world.act_as(staff(ops, "ops"))
    imei = new_imei()
    assert (await world.client.post(DEVICES, json={"imei": imei, "model": "FMB140"})).status_code == 201
    assign = f"{DEVICES}/{imei}/assign"
    r = await world.client.post(assign, json={"tenant_id": str(tenant)})
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["tenant_id"]) == ("assigned", str(tenant))
    refused(await world.client.post(assign, json={"tenant_id": str(tenant)}), 409, "device_not_in_stock")

    world.act_as(member(owner, tenant, "owner"))
    vehicle = await added(world)
    r = await world.client.put(f"/fleet/vehicles/{vehicle['id']}/tracker", json={"imei": imei})
    assert r.status_code == 200, r.text
    assert r.json()["current_imei"] == imei


async def test_assigning_a_tracker_refuses_an_unknown_tracker_or_fleet_and_an_inactive_fleet(world):
    imei = await stocked(world)
    assign = f"{DEVICES}/{imei}/assign"
    invalid(await world.client.post(assign, json={}), "body.tenant_id", "missing")
    invalid(await world.client.post(assign, json={"tenant_id": "fleet-one"}), "body.tenant_id", "uuid_parsing")
    _, tenant = await fleet(world)
    body = {"tenant_id": str(tenant)}
    invalid(await world.client.post(assign, json={**body, "status": "online"}), "body.status", "extra_forbidden")
    refused(await world.client.post(assign, json={"tenant_id": str(uuid4())}), 404, "tenant_not_found")
    refused(await world.client.post(f"{DEVICES}/{new_imei()}/assign", json=body), 404, "device_unknown")
    world.act_as(staff(BOOTSTRAP, "super", step_up=True))
    suspend = {"status": "suspended"}
    assert (await world.client.post(f"/staff/fleets/{tenant}/status", json=suspend)).status_code == 204
    refused(await world.client.post(assign, json=body), 403, "tenant_inactive")
    assert (await world.client.get(f"{DEVICES}/{imei}")).json()["tenant_id"] is None


async def test_a_trackers_commands_come_newest_first_with_its_access_secrets_masked(world, api_db):
    imei = new_imei()
    adm = DeviceAdmin(api_db, BOOTSTRAP)
    await adm.add_to_stock(imei, "FMB140")
    first = await adm.enqueue_command(imei, "getver")
    second = await adm.enqueue_command(imei, "setparam 3003:adm1;3004:pw9x2;802:4821")
    support = await staff_user(world, "support")
    world.act_as(staff(support, "support"))

    r = await world.client.get(f"{DEVICES}/{imei}/commands")
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert [(c["id"], c["command"], c["status"]) for c in items] == [
        (second, "setparam 3003:***;3004:***;802:***", "queued"),
        (first, "getver", "queued"),
    ]
    assert not {"adm1", "pw9x2", "4821"} & set(r.text.replace(";", " ").replace(":", " ").split())
    r = await world.client.get(f"{DEVICES}/{imei}/commands", params={"limit": 1})
    assert [c["id"] for c in r.json()["items"]] == [second]


async def test_rejected_trackers_are_listed_until_one_is_added_to_stock(world, listener_db):
    imei = new_imei()
    await listener_db.call_value("devices.note_rejected", imei, "10.0.0.7:5000")
    world.act_as(staff(await staff_user(world, "support"), "support"))
    seen = {x["imei"]: x for x in (await world.client.get(f"{DEVICES}/rejected")).json()["items"]}
    assert seen[imei]["attempts"] == 1 and seen[imei]["peer"] == "10.0.0.7:5000"
    world.act_as(staff(BOOTSTRAP, "super"))
    assert (await world.client.post(DEVICES, json={"imei": imei, "model": "FMB150"})).status_code == 201
    assert imei not in [x["imei"] for x in (await world.client.get(f"{DEVICES}/rejected")).json()["items"]]


async def test_only_staff_with_the_inventory_permissions_reach_the_tracker_routes(world):
    imei = await stocked(world)
    owner, tenant = await fleet(world)
    finance = await staff_user(world, "finance")
    support = await staff_user(world, "support")
    reads = [
        ("GET", DEVICES, None),
        ("GET", f"{DEVICES}/rejected", None),
        ("GET", f"{DEVICES}/{imei}", None),
        ("GET", f"{DEVICES}/{imei}/commands", None),
    ]
    writes = [
        ("POST", DEVICES, {"imei": new_imei(), "model": "FMB140"}),
        ("POST", f"{DEVICES}/{imei}/assign", {"tenant_id": str(tenant)}),
        ("POST", f"{DEVICES}/{imei}/commissioned", None),
        ("POST", f"{DEVICES}/{imei}/quarantine/clear", {"accept_iccid": False}),
    ]
    for actor in (member(owner, tenant, "owner"), staff(finance, "finance", step_up=True)):
        world.act_as(actor)
        for method, path, body in reads + writes:
            refused(await world.client.request(method, path, json=body), 403, "permission_denied")
    world.act_as(staff(support, "support", step_up=True))
    for method, path, body in reads:
        r = await world.client.request(method, path, json=body)
        assert r.status_code == 200, (path, r.text)
    for method, path, body in writes:
        refused(await world.client.request(method, path, json=body), 403, "permission_denied")
    world.act_as(None)
    for method, path, body in reads + writes:
        refused(await world.client.request(method, path, json=body), 401, "unauthenticated")


async def test_tracker_routes_refuse_bad_input_at_the_edge_and_answer_the_procedures_refusals(world):
    imei = await stocked(world)
    invalid(await world.client.get(f"{DEVICES}/35209309"), "path.imei", "string_pattern_mismatch")
    invalid(await world.client.get(DEVICES, params={"imei": "3520a"}), "query.imei", "string_pattern_mismatch")
    invalid(await world.client.get(DEVICES, params={"q": "a\x00"}), "query.q", "string_pattern_mismatch")
    invalid(await world.client.get(DEVICES, params={"offset": -1}), "query.offset", "greater_than_equal")
    invalid(await world.client.get(DEVICES, params={"plate": "KDA%"}), "query.plate", "string_pattern_mismatch")
    invalid(await world.client.get(DEVICES, params={"status": "stolen"}), "query.status", "literal_error")
    invalid(await world.client.get(DEVICES, params={"limit": 501}), "query.limit", "less_than_equal")
    invalid(
        await world.client.get(f"{DEVICES}/{imei}/commands", params={"limit": 0}), "query.limit", "greater_than_equal"
    )
    body = {"imei": new_imei(), "model": "FMB140"}
    invalid(await world.client.post(DEVICES, json={**body, "status": "assigned"}), "body.status", "extra_forbidden")
    invalid(
        await world.client.post(DEVICES, json={**body, "tenant_id": str(uuid4())}), "body.tenant_id", "extra_forbidden"
    )
    invalid(
        await world.client.post(DEVICES, json={**body, "sim_iccid": "8925"}),
        "body.sim_iccid",
        "string_pattern_mismatch",
    )
    clear = f"{DEVICES}/{imei}/quarantine/clear"
    world.act_as(staff(BOOTSTRAP, "super", step_up=True))
    invalid(await world.client.post(clear, json={}), "body.accept_iccid", "missing")
    invalid(await world.client.post(clear, json={"accept_iccid": True}), "body", "value_error")
    invalid(
        await world.client.post(clear, json={"accept_iccid": True, "expected_iccid": "8925"}),
        "body.expected_iccid",
        "string_pattern_mismatch",
    )

    wrong_digit = imei[:-1] + str((int(imei[-1]) + 1) % 10)
    refused(await world.client.post(DEVICES, json={"imei": wrong_digit, "model": "FMB140"}), 400, "imei_check_digit")
    refused(await world.client.post(DEVICES, json={"imei": new_imei(), "model": "FMB999"}), 400, "model_unknown")
    unknown = new_imei()
    refused(await world.client.get(f"{DEVICES}/{unknown}"), 404, "not_found")
    refused(await world.client.post(f"{DEVICES}/{unknown}/commissioned"), 404, "device_unknown")
    refused(
        await world.client.post(f"{DEVICES}/{unknown}/quarantine/clear", json={"accept_iccid": False}),
        404,
        "device_unknown",
    )
    assert (await world.client.get(f"{DEVICES}/{unknown}/commands")).json() == {"items": []}


async def test_accepting_a_reported_sim_writes_only_that_trackers_own_attested_sim(world, listener_db):
    owner, tenant = await fleet(world)
    world.act_as(staff(BOOTSTRAP, "super"))
    mine, other = new_imei(), new_imei()
    sim, other_sim, chosen = new_iccid(), new_iccid(), new_iccid()
    for imei, iccid in ((mine, sim), (other, other_sim)):
        r = await world.client.post(DEVICES, json={"imei": imei, "model": "FMB140", "sim_iccid": iccid})
        assert r.status_code == 201, r.text
    assert (await world.client.post(f"{DEVICES}/{mine}/assign", json={"tenant_id": str(tenant)})).status_code == 200
    await listener_db.call_value("devices.attest_sim", mine, sim)
    await listener_db.call_value("devices.attest_sim", other, other_sim)
    clear = f"{DEVICES}/{mine}/quarantine/clear"

    world.act_as(member(owner, tenant, "owner"))
    refused(
        await world.client.post(clear, json={"accept_iccid": True, "expected_iccid": sim}), 403, "permission_denied"
    )
    ops = await staff_user(world, "ops")
    world.act_as(staff(ops, "ops"))
    refused(await world.client.post(clear, json={"accept_iccid": False}), 403, "step_up_required")

    world.act_as(staff(ops, "ops", step_up=True))
    for field, value in (
        ("sim_iccid", chosen),
        ("attested_iccid", chosen),
        ("quarantined", False),
        ("tenant_id", str(uuid4())),
        ("imei", other),
    ):
        body = {"accept_iccid": True, "expected_iccid": sim, field: value}
        invalid(await world.client.post(clear, json=body), f"body.{field}", "extra_forbidden")
    refused(
        await world.client.post(clear, json={"accept_iccid": True, "expected_iccid": chosen}),
        409,
        "attestation_changed",
    )

    await listener_db.call_value("devices.attest_sim", mine, other_sim)
    taken = {"accept_iccid": True, "expected_iccid": other_sim}
    refused(await world.client.post(clear, json=taken), 409, "iccid_in_use")
    got = {imei: (await world.client.get(f"{DEVICES}/{imei}")).json() for imei in (mine, other)}
    assert (got[mine]["sim_iccid"], got[mine]["attested_iccid"], got[mine]["sim_matches"]) == (sim, other_sim, False)
    assert (got[mine]["tenant_id"], got[other]["sim_iccid"], got[other]["tenant_id"]) == (str(tenant), other_sim, None)
