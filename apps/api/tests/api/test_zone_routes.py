"""The zones route through `create_app` against the published procedures, with a seeded actor in place of the bearer
token: every member reads the published set with the version trips record; an editor drafts, edits and publishes the
next version, with the tag that keeps a publish to the draft as shown; and each gate as the client sees it. The zone
rules themselves are pgTAP's (`db/tests/fleet`)."""

import dataclasses
from uuid import uuid4

from rada.identity.actor import Actor
from tests.api.world import BOOTSTRAP, fleet, invalid, member, new_phone, refused, staff, staff_user

ZONES = "/fleet/zones"
DRAFT = f"{ZONES}/draft"


def zone_store(world):
    return world.app.state.services.fleet


async def test_only_the_published_set_is_shown_with_its_version(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    store = zone_store(world)
    assert (await world.client.get(ZONES)).json() == {"zone_set": None, "items": []}

    town = await store.zone_upsert(owner, tenant, None, "Town", -1.28333, 36.81667, 150, True)
    await store.zone_upsert(owner, tenant, None, "Allsops", -1.24, 36.85, 300)
    assert (await world.client.get(ZONES)).json() == {"zone_set": None, "items": []}

    first = await store.zone_set_publish(owner, tenant)
    r = await world.client.get(ZONES)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["zone_set"]["id"] == str(first.id)
    assert (body["zone_set"]["version"], body["zone_set"]["zones"]) == (1, 2)
    assert body["zone_set"]["published_at"] is not None
    shown = [(z["name"], z["main"], z["radius_m"]) for z in body["items"]]
    assert shown == [("Town", True, 150), ("Allsops", False, 300)]
    assert body["items"][0]["lat"] == -1.28333 and body["items"][0]["lon"] == 36.81667
    assert set(body["zone_set"]) == {"id", "version", "published_at", "zones"}
    assert set(body["items"][0]) == {"id", "name", "lat", "lon", "radius_m", "main", "aliases"}

    draft = await store.zone_set_create(owner, tenant)
    renamed = next(z for z in await store.zones_list(owner, tenant, draft.id) if z.name == "Town")
    await store.zone_upsert(owner, tenant, renamed.id, "Kencom", town.lat, town.lon, 150, True)
    assert (await world.client.get(ZONES)).json() == body

    await store.zone_set_publish(owner, tenant)
    body = (await world.client.get(ZONES)).json()
    assert body["zone_set"]["version"] == 2
    assert [z["name"] for z in body["items"]] == ["Kencom", "Allsops"]


async def test_every_member_reads_the_zones_and_no_one_outside_the_fleet_does(world, admin):
    owner_a, a = await fleet(world)
    _, b = await fleet(world)
    store = zone_store(world)
    await store.zone_upsert(owner_a, a, None, "Town", -1.28333, 36.81667, 150, True)
    await store.zone_set_publish(owner_a, a)

    world.act_as(member(owner_a, a, "viewer"))
    assert [z["name"] for z in (await world.client.get(ZONES)).json()["items"]] == ["Town"]
    scoped = await world.users.user_create(BOOTSTRAP, "owner_user", new_phone(), None, "Scoped Manager", None)
    await admin.execute(
        "insert into tenancy.memberships(tenant_id, user_id, role, vehicle_scope) values ($1, $2, 'manager', $3)",
        a,
        scoped,
        ["KAA 001A"],
    )
    world.act_as(member(scoped, a, "manager"))
    assert [z["name"] for z in (await world.client.get(ZONES)).json()["items"]] == ["Town"]

    world.act_as(member(owner_a, b, "owner"))
    refused(await world.client.get(ZONES), 403, "not_a_member")
    world.act_as(staff(await staff_user(world, "support"), "support"))
    refused(await world.client.get(ZONES), 403, "permission_denied")
    world.act_as(Actor(user_id=owner_a, kind="owner_user", session_id=uuid4()))
    refused(await world.client.get(ZONES), 403, "permission_denied")
    world.act_as(None)
    refused(await world.client.get(ZONES), 401, "unauthenticated")


def zone(name: str, radius_m: int = 150, *, main: bool = False, lat: float = -1.28333, lon: float = 36.81667) -> dict:
    return {"name": name, "lat": lat, "lon": lon, "radius_m": radius_m, "main": main}


async def test_an_editor_drafts_zones_and_publishes_them_as_the_next_version(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "manager"))
    assert (await world.client.get(DRAFT)).json() == {"zone_set": None, "items": []}

    r = await world.client.post(f"{DRAFT}/zones", json=zone("Town", main=True))
    assert r.status_code == 201, r.text
    town = r.json()
    assert set(town) == {"id", "name", "lat", "lon", "radius_m", "main", "aliases"}
    await world.client.post(f"{DRAFT}/zones", json=zone("  Allsops ", 300, lat=-1.24, lon=36.85))
    draft = (await world.client.get(DRAFT)).json()
    assert set(draft["zone_set"]) == {"id", "zones", "created_at", "tag"}
    assert draft["zone_set"]["zones"] == 2
    assert [(z["name"], z["main"]) for z in draft["items"]] == [("Town", True), ("Allsops", False)]
    assert (await world.client.post(DRAFT)).json() == draft
    assert (await world.client.get(ZONES)).json() == {"zone_set": None, "items": []}

    r = await world.client.post(f"{DRAFT}/publish", json={"tag": draft["zone_set"]["tag"]})
    assert r.status_code == 200, r.text
    assert (r.json()["id"], r.json()["version"], r.json()["zones"]) == (draft["zone_set"]["id"], 1, 2)
    assert (await world.client.get(DRAFT)).json() == {"zone_set": None, "items": []}
    assert [z["name"] for z in (await world.client.get(ZONES)).json()["items"]] == ["Town", "Allsops"]

    reopened = (await world.client.post(DRAFT)).json()
    assert [z["name"] for z in reopened["items"]] == ["Town", "Allsops"]
    assert town["id"] not in {z["id"] for z in reopened["items"]}
    refused(
        await world.client.put(f"{DRAFT}/zones/{town['id']}", json=zone("Kencom", main=True)), 409, "zone_set_published"
    )
    refused(await world.client.delete(f"{DRAFT}/zones/{town['id']}"), 409, "zone_set_published")

    copy = {z["name"]: z["id"] for z in reopened["items"]}
    r = await world.client.put(f"{DRAFT}/zones/{copy['Allsops']}", json=zone("Allsops", 400, main=True))
    assert (r.status_code, r.json()["main"], r.json()["radius_m"]) == (200, True, 400), r.text
    termini = {z["name"]: z["main"] for z in (await world.client.get(DRAFT)).json()["items"]}
    assert termini == {"Town": True, "Allsops": True}
    r = await world.client.put(f"{DRAFT}/zones/{copy['Town']}", json=zone("Kencom"))
    assert (r.json()["name"], r.json()["main"]) == ("Kencom", False), r.text
    assert (await world.client.delete(f"{DRAFT}/zones/{copy['Town']}")).status_code == 204
    refused(await world.client.delete(f"{DRAFT}/zones/{copy['Town']}"), 404, "not_found")

    refused(
        await world.client.post(f"{DRAFT}/publish", json={"tag": reopened["zone_set"]["tag"]}), 409, "draft_changed"
    )
    shown = (await world.client.get(DRAFT)).json()
    r = await world.client.post(f"{DRAFT}/publish", json={"tag": shown["zone_set"]["tag"]})
    assert (r.status_code, r.json()["version"], r.json()["zones"]) == (200, 2, 1), r.text
    assert [(z["name"], z["radius_m"]) for z in (await world.client.get(ZONES)).json()["items"]] == [("Allsops", 400)]


async def test_a_draft_that_cannot_be_published_says_why_and_publishing_needs_a_step_up(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    no_tag = {"tag": "0" * 32}
    refused(await world.client.post(f"{DRAFT}/publish", json=no_tag), 409, "zone_set_empty")
    empty = (await world.client.post(DRAFT)).json()
    assert (empty["zone_set"]["zones"], empty["items"]) == (0, [])
    refused(await world.client.post(f"{DRAFT}/publish", json={"tag": empty["zone_set"]["tag"]}), 409, "zone_set_empty")

    await world.client.post(f"{DRAFT}/zones", json=zone("Town"))
    tag = (await world.client.get(DRAFT)).json()["zone_set"]["tag"]
    refused(await world.client.post(f"{DRAFT}/publish", json={"tag": tag}), 409, "main_zone_required")

    world.act_as(member(owner, tenant, "owner", step_up=False))
    added = await world.client.post(f"{DRAFT}/zones", json=zone("Ngara", main=True, lat=-1.27, lon=36.82))
    assert added.status_code == 201, added.text
    tag = (await world.client.get(DRAFT)).json()["zone_set"]["tag"]
    refused(await world.client.post(f"{DRAFT}/publish", json={"tag": tag}), 403, "step_up_required")
    assert (await world.client.get(ZONES)).json()["zone_set"] is None


async def test_a_zone_is_checked_at_the_server_and_names_only_its_own_fields(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    add = f"{DRAFT}/zones"
    for field, value, kind in [
        ("lat", 90.5, "less_than_equal"),
        ("lat", -91, "greater_than_equal"),
        ("lon", 180.01, "less_than_equal"),
        ("lon", -181, "greater_than_equal"),
        ("radius_m", 19, "greater_than_equal"),
        ("radius_m", 20001, "less_than_equal"),
        ("radius_m", 150.5, "int_from_float"),
        ("name", "   ", "string_too_short"),
        ("name", "x" * 61, "string_too_long"),
        ("main", "maybe", "bool_parsing"),
    ]:
        invalid(await world.client.post(add, json={**zone("Town"), field: value}), f"body.{field}", kind)
    for code in (0x00, 0x0A, 0x1B, 0x7F, 0x202A, 0x202E, 0x2066, 0x2069):
        named = zone(f"Town{chr(code)}gate")
        invalid(await world.client.post(add, json=named), "body.name", "value_error")
    nan = b'{"name": "Town", "lat": NaN, "lon": 36.8, "radius_m": 150, "main": false}'
    invalid(
        await world.client.post(add, content=nan, headers={"content-type": "application/json"}),
        "body.lat",
        "finite_number",
    )
    for extra in ("zone_set_id", "tenant_id", "id"):
        invalid(
            await world.client.post(add, json={**zone("Town"), extra: str(uuid4())}), f"body.{extra}", "extra_forbidden"
        )
    partial = {k: v for k, v in zone("Town").items() if k != "radius_m"}
    invalid(await world.client.put(f"{DRAFT}/zones/{uuid4()}", json=partial), "body.radius_m", "missing")
    unflagged = {k: v for k, v in zone("Town").items() if k != "main"}
    invalid(await world.client.post(add, json=unflagged), "body.main", "missing")
    invalid(await world.client.put(f"{DRAFT}/zones/{uuid4()}", json=unflagged), "body.main", "missing")
    invalid(
        await world.client.post(f"{DRAFT}/publish", json={"tag": "not-a-tag"}), "body.tag", "string_pattern_mismatch"
    )
    invalid(await world.client.put(f"{DRAFT}/zones/not-a-uuid", json=zone("Town")), "path.zone_id", "uuid_parsing")
    assert (await world.client.get(DRAFT)).json() == {"zone_set": None, "items": []}


async def test_only_editors_of_the_fleet_reach_its_draft(world):
    owner_a, a = await fleet(world)
    owner_b, b = await fleet(world)
    world.act_as(member(owner_b, b, "owner"))
    theirs = (await world.client.post(f"{DRAFT}/zones", json=zone("Theirs", main=True))).json()
    world.act_as(member(owner_a, a, "owner"))
    mine = (await world.client.post(f"{DRAFT}/zones", json=zone("Mine", main=True))).json()
    refused(await world.client.put(f"{DRAFT}/zones/{theirs['id']}", json=zone("Taken")), 404, "zone_not_found")
    refused(await world.client.delete(f"{DRAFT}/zones/{theirs['id']}"), 404, "not_found")
    assert [z["name"] for z in (await world.client.get(DRAFT)).json()["items"]] == ["Mine"]

    calls = [
        ("GET", DRAFT, None),
        ("POST", DRAFT, None),
        ("POST", f"{DRAFT}/zones", zone("Town")),
        ("PUT", f"{DRAFT}/zones/{mine['id']}", zone("Town")),
        ("DELETE", f"{DRAFT}/zones/{mine['id']}", None),
        ("POST", f"{DRAFT}/publish", {"tag": "0" * 32}),
    ]
    for actor, status, code in [
        (member(owner_a, a, "viewer"), 403, "permission_denied"),
        (member(owner_a, a, "member"), 403, "permission_denied"),
        (member(owner_a, b, "owner"), 403, "not_a_member"),
        (staff(await staff_user(world, "support"), "support", step_up=True), 403, "permission_denied"),
        (Actor(user_id=owner_a, kind="owner_user", session_id=uuid4()), 403, "permission_denied"),
        (None, 401, "unauthenticated"),
    ]:
        world.act_as(actor)
        for method, url, body in calls:
            refused(await world.client.request(method, url, json=body), status, code)
    world.act_as(member(owner_b, b, "owner"))
    assert [z["name"] for z in (await world.client.get(DRAFT)).json()["items"]] == ["Theirs"]


async def test_a_manager_scoped_to_some_plates_reads_the_zones_but_never_edits_them(world, admin):
    """Zones are fleet-wide geometry, so editing them is for members who see the whole fleet."""
    owner, tenant = await fleet(world)
    scoped = await world.users.user_create(BOOTSTRAP, "owner_user", new_phone(), None, "Scoped Manager", None)
    plates = ["KAA 001A"]
    await admin.execute(
        "insert into tenancy.memberships(tenant_id, user_id, role, vehicle_scope) values ($1, $2, 'manager', $3)",
        tenant,
        scoped,
        plates,
    )
    world.act_as(dataclasses.replace(member(scoped, tenant, "manager"), vehicle_scope=frozenset(plates)))
    assert (await world.client.get(ZONES)).status_code == 200
    refused(await world.client.post(f"{DRAFT}/zones", json=zone("Town", main=True)), 403, "permission_denied")
    refused(await world.client.post(DRAFT), 403, "permission_denied")
    refused(await world.client.post(f"{DRAFT}/publish", json={"tag": "0" * 32}), 403, "permission_denied")
    world.act_as(member(owner, tenant, "owner"))
    assert (await world.client.get(DRAFT)).json() == {"zone_set": None, "items": []}


def area(name: str = "Kahawa Stage", radius_m: int = 120, *, overnight: bool | None = False, **at: float) -> dict:
    return {"name": name, "lat": -1.19, "lon": 36.93, "radius_m": radius_m, "overnight": overnight, **at}


async def test_an_area_is_named_and_live_at_once_without_publishing_the_open_draft(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "manager"))
    r = await world.client.post(ZONES, json=area(" Kahawa Stage "))
    assert r.status_code == 201, r.text
    named = r.json()
    assert (named["name"], named["radius_m"], named["main"]) == ("Kahawa Stage", 120, True)
    assert set(named) == {"id", "name", "lat", "lon", "radius_m", "main", "aliases"}
    assert (await world.client.post(ZONES, json=area())).json() == named
    assert (await world.client.get(ZONES)).json()["zone_set"]["version"] == 1

    await world.client.post(f"{DRAFT}/zones", json=zone("Not Ready", main=True))
    yard = await world.client.post(ZONES, json=area("Yard", overnight=True, lat=-1.21))
    assert (yard.status_code, yard.json()["main"]) == (201, False), yard.text
    shown = (await world.client.get(ZONES)).json()
    assert (shown["zone_set"]["version"], [z["name"] for z in shown["items"]]) == (2, ["Kahawa Stage", "Yard"])
    draft = (await world.client.get(DRAFT)).json()
    assert [z["name"] for z in draft["items"]] == ["Kahawa Stage", "Not Ready", "Yard"]
    for taken in ("YARD", "Not Ready"):
        refused(await world.client.post(ZONES, json=area(taken, lat=-1.25)), 409, "zone_name_taken")


async def test_naming_an_area_needs_a_step_up_and_a_member_who_edits_the_whole_fleets_zones(world):
    owner, tenant = await fleet(world)
    _, other = await fleet(world)
    scoped = dataclasses.replace(member(owner, tenant, "manager"), vehicle_scope=frozenset(["KAA 001A"]))
    for actor, status, code in [
        (member(owner, tenant, "owner", step_up=False), 403, "step_up_required"),
        (scoped, 403, "permission_denied"),
        (member(owner, tenant, "viewer"), 403, "permission_denied"),
        (member(owner, tenant, "member"), 403, "permission_denied"),
        (member(owner, other, "owner"), 403, "not_a_member"),
        (staff(await staff_user(world, "support"), "support", step_up=True), 403, "permission_denied"),
        (None, 401, "unauthenticated"),
    ]:
        world.act_as(actor)
        refused(await world.client.post(ZONES, json=area()), status, code)
    world.act_as(member(owner, tenant, "owner"))
    assert (await world.client.get(ZONES)).json() == {"zone_set": None, "items": []}


async def test_an_area_is_checked_like_a_zone_and_cannot_set_what_rada_decides(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    for field, value, kind in [
        ("lat", 90.5, "less_than_equal"),
        ("lon", -181, "greater_than_equal"),
        ("radius_m", 19, "greater_than_equal"),
        ("radius_m", 20001, "less_than_equal"),
        ("name", "   ", "string_too_short"),
        ("name", f"Town{chr(0x202E)}gate", "value_error"),
        ("overnight", "maybe", "bool_parsing"),
    ]:
        invalid(await world.client.post(ZONES, json={**area(), field: value}), f"body.{field}", kind)
    for extra in ("main", "tenant_id", "zone_set_id", "id"):
        invalid(await world.client.post(ZONES, json={**area(), extra: True}), f"body.{extra}", "extra_forbidden")
    silent = {k: v for k, v in area().items() if k != "overnight"}
    invalid(await world.client.post(ZONES, json=silent), "body.overnight", "missing")
    assert (await world.client.get(ZONES)).json() == {"zone_set": None, "items": []}


async def test_a_place_is_renamed_live_at_once_and_keeps_the_name_it_had(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "manager"))
    named = (await world.client.post(ZONES, json=area("Githurai 44"))).json()
    assert named["aliases"] == []
    names = {"name": " Roundabout ", "aliases": ["Githurai 44"]}
    r = await world.client.put(f"{ZONES}/{named['id']}/names", json=names)
    assert r.status_code == 200, r.text
    saved = r.json()
    assert saved == {**named, "id": saved["id"], "name": "Roundabout", "aliases": ["Githurai 44"]}
    assert (await world.client.put(f"{ZONES}/{named['id']}/names", json=names)).json() == saved
    shown = (await world.client.get(ZONES)).json()
    assert (shown["zone_set"]["version"], shown["items"]) == (2, [saved])
    stale = {"name": "Circle", "aliases": []}
    refused(await world.client.put(f"{ZONES}/{named['id']}/names", json=stale), 409, "zone_names_changed")
    refused(await world.client.post(ZONES, json=area("GITHURAI 44", lat=-1.25)), 409, "zone_name_taken")


async def test_renaming_a_place_needs_a_step_up_and_a_member_who_edits_the_whole_fleets_zones(world):
    owner, tenant = await fleet(world)
    stranger, other = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    named = (await world.client.post(ZONES, json=area())).json()
    path, names = f"{ZONES}/{named['id']}/names", {"name": "Other", "aliases": []}
    scoped = dataclasses.replace(member(owner, tenant, "manager"), vehicle_scope=frozenset(["KAA 001A"]))
    for actor, status, code in [
        (member(owner, tenant, "owner", step_up=False), 403, "step_up_required"),
        (scoped, 403, "permission_denied"),
        (member(owner, tenant, "viewer"), 403, "permission_denied"),
        (member(owner, tenant, "member"), 403, "permission_denied"),
        (member(owner, other, "owner"), 403, "not_a_member"),
        (member(stranger, other, "owner"), 404, "zone_not_found"),
        (None, 401, "unauthenticated"),
    ]:
        world.act_as(actor)
        refused(await world.client.put(path, json=names), status, code)
    world.act_as(member(owner, tenant, "owner"))
    assert (await world.client.get(ZONES)).json()["items"] == [named]


async def test_the_names_of_a_place_are_all_sent_and_nothing_else_is(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    named = (await world.client.post(ZONES, json=area())).json()
    path, names = f"{ZONES}/{named['id']}/names", {"name": "Kahawa", "aliases": ["Wendani"]}
    for body, field, kind in [
        ({"name": "Kahawa"}, "body.aliases", "missing"),
        ({"aliases": []}, "body.name", "missing"),
        ({**names, "name": " "}, "body.name", "string_too_short"),
        ({**names, "aliases": [" "]}, "body.aliases.0", "string_too_short"),
        ({**names, "aliases": [f"Town{chr(0x202E)}gate"]}, "body.aliases.0", "value_error"),
        ({**names, "aliases": [f"Name {i}" for i in range(11)]}, "body.aliases", "too_long"),
        *(
            ({**names, extra: 1}, f"body.{extra}", "extra_forbidden")
            for extra in ("lat", "radius_m", "main", "tenant_id")
        ),
    ]:
        invalid(await world.client.put(path, json=body), field, kind)
    refused(await world.client.put(path, json={**names, "name": "Call 0712345678"}), 400, "name_invalid")
    assert (await world.client.get(ZONES)).json()["items"] == [named]
