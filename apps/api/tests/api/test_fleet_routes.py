"""Vehicle routes through `create_app` against the published procedures, with a seeded actor in place of the bearer
token: the owner's whole round trip, the tracker rules, each gate (wrong fleet, wrong role, a vehicle scope) and each
refused input as the client sees it. The rules themselves are pgTAP's (`db/tests/fleet`)."""

import random
import string
from uuid import uuid4

import pytest

from rada.identity.actor import Actor
from tests.api.world import BOOTSTRAP, fleet, invalid, member, new_phone, refused, staff, staff_user
from tests.core.test_db_errors import luhn_imei

VEHICLES = "/fleet/vehicles"


def new_plate() -> str:
    letters = random.choices(string.ascii_uppercase, k=3)
    return f"K{letters[0]}{letters[1]} {random.randint(0, 999):03d}{letters[2]}"


def new_imei() -> str:
    return luhn_imei(f"35209308{random.randint(0, 999999):06d}")


async def stock(admin, tenant, imei: str | None = None) -> str:
    """A unit in the fleet's inventory, as an install or staff assignment leaves it."""
    imei = imei or new_imei()
    await admin.execute(
        "insert into devices.devices(imei, model, status, tenant_id) values ($1, 'FMB140', 'assigned', $2)",
        imei,
        tenant,
    )
    return imei


async def added(world, plate: str | None = None, **body) -> dict:
    r = await world.client.post(VEHICLES, json={"plate": plate or new_plate(), **body})
    assert r.status_code == 201, r.text
    return r.json()


async def test_a_long_list_is_searched_and_paged_with_its_total(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    plates = sorted(new_plate() for _ in range(5))
    for plate in plates:
        await added(world, plate)

    first = (await world.client.get(VEHICLES, params={"limit": 2})).json()
    last = (await world.client.get(VEHICLES, params={"limit": 2, "offset": 4})).json()
    assert ([v["plate"] for v in first["items"]], first["total"]) == (plates[:2], 5)
    assert ([v["plate"] for v in last["items"]], last["total"]) == (plates[4:], 5)

    wanted = plates[3]
    part = (await world.client.get(VEHICLES, params={"q": wanted.split()[1].lower()})).json()
    assert wanted in [v["plate"] for v in part["items"]]
    squeezed = (await world.client.get(VEHICLES, params={"q": wanted.replace(" ", "").lower()})).json()
    assert ([v["plate"] for v in squeezed["items"]], squeezed["total"]) == ([wanted], 1)


async def test_an_owner_adds_edits_tracks_and_retires_a_vehicle(world, admin):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    plate = new_plate()
    v = await added(world, plate.lower(), model="Toyota Hiace")
    assert (v["plate"], v["model"], v["seats"], v["status"]) == (plate, "Toyota Hiace", None, "active")
    assert (v["current_imei"], v["payment_target_kind"], v["payment_target_ref"]) == (None, None, None)
    assert "tenant_id" not in v
    refused(await world.client.post(VEHICLES, json={"plate": plate}), 409, "plate_in_use")
    path = f"{VEHICLES}/{v['id']}"

    assert (await world.client.get(VEHICLES)).json() == {"items": [v], "total": 1}
    assert (await world.client.get(path)).json() == v
    r = await world.client.get(VEHICLES, params={"q": plate[:4].lower(), "status": "active"})
    assert [x["id"] for x in r.json()["items"]] == [v["id"]]
    assert (await world.client.get(VEHICLES, params={"with_device": "true"})).json() == {"items": [], "total": 0}

    r = await world.client.patch(path, json={"seats": 14})
    assert (r.json()["model"], r.json()["seats"]) == ("Toyota Hiace", 14), r.text
    r = await world.client.patch(path, json={"model": None})
    assert (r.json()["model"], r.json()["seats"]) == (None, 14), r.text
    r = await world.client.patch(path, json={"model": "Nissan Caravan", "seats": None})
    assert (r.json()["model"], r.json()["seats"]) == ("Nissan Caravan", None), r.text

    imei = await stock(admin, tenant)
    for _ in range(2):
        r = await world.client.put(f"{path}/tracker", json={"imei": imei})
        assert r.status_code == 200 and r.json()["current_imei"] == imei, r.text
    assert [x["id"] for x in (await world.client.get(VEHICLES, params={"with_device": "true"})).json()["items"]] == [
        v["id"]
    ]

    assert (await world.client.post(f"{path}/status", json={"status": "retired"})).status_code == 204
    r = await world.client.get(path)
    assert (r.json()["status"], r.json()["current_imei"]) == ("retired", None), r.text
    refused(await world.client.delete(f"{path}/tracker"), 404, "not_found")
    assert (await world.client.get(VEHICLES, params={"status": "active"})).json() == {"items": [], "total": 0}


async def test_a_tracker_comes_only_from_the_fleets_own_stock_and_one_vehicle_at_a_time(world, admin):
    owner, tenant = await fleet(world)
    _, other = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    first, second = (await added(world))["id"], (await added(world))["id"]

    refused(await world.client.put(f"{VEHICLES}/{first}/tracker", json={"imei": new_imei()}), 404, "device_not_found")
    theirs = await stock(admin, other)
    refused(await world.client.put(f"{VEHICLES}/{first}/tracker", json={"imei": theirs}), 404, "device_not_found")

    imei = await stock(admin, tenant)
    assert (await world.client.put(f"{VEHICLES}/{first}/tracker", json={"imei": imei})).status_code == 200
    refused(await world.client.put(f"{VEHICLES}/{second}/tracker", json={"imei": imei}), 409, "device_in_use")
    assert (await world.client.delete(f"{VEHICLES}/{first}/tracker")).status_code == 204
    refused(await world.client.delete(f"{VEHICLES}/{first}/tracker"), 404, "not_found")
    r = await world.client.put(f"{VEHICLES}/{second}/tracker", json={"imei": imei})
    assert r.status_code == 200 and r.json()["current_imei"] == imei, r.text
    assert (await world.client.get(f"{VEHICLES}/{first}")).json()["current_imei"] is None


async def test_vehicle_routes_reach_only_the_actors_own_fleet(world, admin):
    owner_a, a = await fleet(world)
    owner_b, b = await fleet(world)
    world.act_as(member(owner_b, b, "owner"))
    theirs = (await added(world))["id"]
    imei = await stock(admin, a)

    world.act_as(member(owner_a, a, "owner"))
    path = f"{VEHICLES}/{theirs}"
    refused(await world.client.get(path), 404, "vehicle_not_found")
    refused(await world.client.patch(path, json={"seats": 14}), 404, "vehicle_not_found")
    refused(await world.client.post(f"{path}/status", json={"status": "sold"}), 404, "vehicle_not_found")
    refused(await world.client.put(f"{path}/tracker", json={"imei": imei}), 404, "vehicle_not_found")
    refused(await world.client.delete(f"{path}/tracker"), 404, "vehicle_not_found")
    assert (await world.client.get(VEHICLES)).json() == {"items": [], "total": 0}

    world.act_as(member(owner_a, b, "owner"))
    refused(await world.client.get(VEHICLES), 403, "not_a_member")
    refused(await world.client.post(VEHICLES, json={"plate": new_plate()}), 403, "not_a_member")
    world.act_as(staff(await staff_user(world, "support"), "support"))
    refused(await world.client.get(VEHICLES), 403, "permission_denied")
    world.act_as(Actor(user_id=owner_a, kind="owner_user", session_id=uuid4()))
    refused(await world.client.get(VEHICLES), 403, "permission_denied")


async def test_a_viewer_reads_the_vehicles_and_changes_none(world, admin):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    v = await added(world)
    imei = await stock(admin, tenant)
    path = f"{VEHICLES}/{v['id']}"

    world.act_as(member(owner, tenant, "viewer"))
    assert (await world.client.get(VEHICLES)).json() == {"items": [v], "total": 1}
    assert (await world.client.get(path)).json() == v
    refused(await world.client.post(VEHICLES, json={"plate": new_plate()}), 403, "permission_denied")
    refused(await world.client.patch(path, json={"seats": 14}), 403, "permission_denied")
    refused(await world.client.post(f"{path}/status", json={"status": "sold"}), 403, "permission_denied")
    refused(await world.client.put(f"{path}/tracker", json={"imei": imei}), 403, "permission_denied")
    refused(await world.client.delete(f"{path}/tracker"), 403, "permission_denied")


async def test_taking_a_vehicle_off_tracking_needs_a_step_up_and_adding_or_editing_does_not(world, admin):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "manager", step_up=False))
    v = await added(world)
    path = f"{VEHICLES}/{v['id']}"
    r = await world.client.patch(path, json={"seats": 14})
    assert r.status_code == 200, r.text
    imei = await stock(admin, tenant)
    refused(await world.client.post(f"{path}/status", json={"status": "retired"}), 403, "step_up_required")
    refused(await world.client.put(f"{path}/tracker", json={"imei": imei}), 403, "step_up_required")
    refused(await world.client.delete(f"{path}/tracker"), 403, "step_up_required")
    r = await world.client.get(path)
    assert (r.json()["status"], r.json()["current_imei"]) == ("active", None), r.text


async def test_a_scoped_manager_sees_and_edits_only_their_plates(world, admin):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    mine, other = await added(world), await added(world)
    manager = await world.users.user_create(BOOTSTRAP, "owner_user", new_phone(), None, "Scoped Manager", None)
    await admin.execute(
        "insert into tenancy.memberships(tenant_id, user_id, role, vehicle_scope) values ($1, $2, 'manager', $3)",
        tenant,
        manager,
        [mine["plate"]],
    )

    world.act_as(member(manager, tenant, "manager"))
    assert [x["id"] for x in (await world.client.get(VEHICLES)).json()["items"]] == [mine["id"]]
    assert (await world.client.get(VEHICLES, params={"offset": 1})).json() == {"items": [], "total": 1}
    refused(await world.client.get(f"{VEHICLES}/{other['id']}"), 404, "vehicle_not_found")
    refused(await world.client.patch(f"{VEHICLES}/{other['id']}", json={"seats": 14}), 404, "vehicle_not_found")
    r = await world.client.patch(f"{VEHICLES}/{mine['id']}", json={"seats": 14})
    assert r.status_code == 200 and r.json()["seats"] == 14, r.text


ID = "00000000-0000-4000-8000-0000000000aa"


@pytest.mark.parametrize(
    ("method", "path", "body", "field", "kind"),
    [
        ("post", VEHICLES, {"plate": "KDA 123A", "seats": 14}, "body.seats", "extra_forbidden"),
        ("post", VEHICLES, {"plate": "KDA 123A", "status": "sold"}, "body.status", "extra_forbidden"),
        ("post", VEHICLES, {"plate": "NOT PLATE"}, "body.plate", "value_error"),
        ("post", VEHICLES, {"model": "Hiace"}, "body.plate", "missing"),
        ("post", VEHICLES, {"plate": "KDA 123A", "model": "x" * 61}, "body.model", "string_too_long"),
        ("post", VEHICLES, {"plate": "KDA 123A", "model": "   "}, "body.model", "string_too_short"),
        ("patch", f"{VEHICLES}/{ID}", {}, "body", "value_error"),
        ("patch", f"{VEHICLES}/{ID}", {"plate": "KDB 111B"}, "body.plate", "extra_forbidden"),
        ("patch", f"{VEHICLES}/{ID}", {"current_imei": "352093081452991"}, "body.current_imei", "extra_forbidden"),
        ("patch", f"{VEHICLES}/{ID}", {"seats": 0}, "body.seats", "greater_than_equal"),
        ("patch", f"{VEHICLES}/{ID}", {"seats": 81}, "body.seats", "less_than_equal"),
        ("patch", "/fleet/vehicles/KDA-123A", {"seats": 14}, "path.vehicle_id", "uuid_parsing"),
        ("post", f"{VEHICLES}/{ID}/status", {"status": "stolen"}, "body.status", "literal_error"),
        ("put", f"{VEHICLES}/{ID}/tracker", {"imei": "35209308145299"}, "body.imei", "string_pattern_mismatch"),
        ("put", f"{VEHICLES}/{ID}/tracker", {"imei": "352093081452991", "at": "now"}, "body.at", "extra_forbidden"),
    ],
    ids=[
        "create-seats",
        "create-status",
        "create-plate",
        "create-no-plate",
        "create-long-model",
        "create-blank-model",
        "patch-empty",
        "patch-plate",
        "patch-imei",
        "patch-seats-low",
        "patch-seats-high",
        "patch-bad-id",
        "status-unknown",
        "tracker-short",
        "tracker-extra",
    ],
)
async def test_a_refused_input_is_named_to_the_client(world, method, path, body, field, kind):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    invalid(await world.client.request(method.upper(), path, json=body), field, kind)


async def test_the_list_is_bounded_where_the_client_can_see_it(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "viewer"))
    invalid(await world.client.get(VEHICLES, params={"limit": 0}), "query.limit", "greater_than_equal")
    invalid(await world.client.get(VEHICLES, params={"limit": 1001}), "query.limit", "less_than_equal")
    invalid(await world.client.get(VEHICLES, params={"offset": -1}), "query.offset", "greater_than_equal")
    invalid(await world.client.get(VEHICLES, params={"offset": 10**9}), "query.offset", "less_than_equal")
    invalid(await world.client.get(VEHICLES, params={"q": "K" * 17}), "query.q", "string_pattern_mismatch")
    invalid(await world.client.get(VEHICLES, params={"status": "stolen"}), "query.status", "literal_error")
    assert (await world.client.get(VEHICLES, params={"limit": 1000})).status_code == 200
