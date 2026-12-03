"""The named stage routes, through `create_app` against the published procedures, with a seeded actor in place of the
bearer token: a fleet suggests a name for one of its published zones, sees the names known near it and what staff
decided, and withdraws; staff work the queue, enter names collected from customers, edit, retire and restore stages
and read the history; the settings take `platform_settings` and a step-up. The rules themselves - the text rule, one
open suggestion per place, the same-name clash, versions and retries - are pgTAP's (`db/tests/fleet/
named_stages.sql`). The queue and the stage list span every test's fleets, so each assertion looks for its own rows."""

from uuid import uuid4

from tests.api.world import BOOTSTRAP, fleet, invalid, member, refused, staff, staff_user

DRAFT = "/fleet/zones/draft"
SUGGESTIONS = "/fleet/stage-suggestions"
QUEUE = "/staff/stage-suggestions"
STAGES = "/staff/stages"


def unique(prefix: str) -> str:
    return f"{prefix} {uuid4().hex[:8]}"


def somewhere() -> tuple[float, float]:
    """A point of its own, so the same-name and one-open-per-place rules never meet another test's rows."""
    n = uuid4().int
    return -1.0 - (n % 100000) / 1e6, 36.5 + (n // 100000 % 100000) / 1e6


async def a_published_zone(world) -> tuple[str, str, str, tuple[float, float]]:
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    lat, lon = somewhere()
    r = await world.client.post(
        f"{DRAFT}/zones", json={"name": "Moi Avenue", "lat": lat, "lon": lon, "radius_m": 150, "main": True}
    )
    assert r.status_code == 201, r.text
    r = await world.client.get(DRAFT)
    r = await world.client.post(f"{DRAFT}/publish", json={"tag": r.json()["zone_set"]["tag"]})
    assert r.status_code == 200, r.text
    zone = (await world.client.get("/fleet/zones")).json()["items"][0]["id"]
    return str(owner), str(tenant), zone, (lat, lon)


async def test_a_fleet_suggests_and_staff_approve_it_as_a_new_stage(world):
    owner, tenant, zone, _ = await a_published_zone(world)
    name = unique("Konja")
    r = await world.client.post(SUGGESTIONS, json={"zone_id": zone, "name": name, "note": "inbound from Thika Road"})
    assert r.status_code == 201, r.text
    suggestion = r.json()
    assert suggestion["status"] == "open" and suggestion["zone_name"] == "Moi Avenue", r.text
    refused(
        await world.client.post(SUGGESTIONS, json={"zone_id": zone, "name": unique("Koja")}), 409, "suggestion_open"
    )

    world.act_as(staff(await staff_user(world, "ops"), "ops"))
    r = await world.client.get(QUEUE, params={"limit": 200})
    assert r.status_code == 200, r.text
    assert any(s["id"] == suggestion["id"] and s["tenant_name"] for s in r.json()["items"]), r.text

    r = await world.client.post(
        f"{QUEUE}/{suggestion['id']}/approve",
        json={"stage_id": None, "name": name, "aliases": ["Koja"], "radius_m": 80, "note": "confirmed by drivers"},
    )
    assert r.status_code == 200, r.text
    stage = r.json()["stage_id"]
    assert r.json()["status"] == "approved" and r.json()["stage_name"] == name, r.text

    r = await world.client.get(f"{STAGES}/{stage}")
    assert r.json()["source"] == "owner" and r.json()["aliases"] == ["Koja"] and r.json()["radius_m"] == 80, r.text
    r = await world.client.get(f"{STAGES}/{stage}/history")
    assert [(v["change"], v["tenant_name"] is not None) for v in r.json()["items"]] == [("approved", True)], r.text

    world.act_as(member(owner, tenant, "owner"))
    r = await world.client.get(SUGGESTIONS, params={"status": "approved"})
    assert r.json()["total"] == 1 and r.json()["items"][0]["decision_note"] == "confirmed by drivers", r.text
    r = await world.client.get(f"/fleet/zones/{zone}/stage-candidates")
    assert r.status_code == 200, r.text
    assert r.json()["items"][0]["name"] == name and r.json()["items"][0]["covers"] is True, r.text


async def test_staff_reject_with_a_reason_and_the_fleet_withdraws(world):
    owner, tenant, zone, _ = await a_published_zone(world)
    first = (await world.client.post(SUGGESTIONS, json={"zone_id": zone, "name": unique("Prestije")})).json()
    world.act_as(staff(await staff_user(world, "ops"), "ops"))
    r = await world.client.post(f"{QUEUE}/{first['id']}/reject", json={"reason": "a misspelling of Prestige"})
    assert r.status_code == 200 and r.json()["status"] == "rejected", r.text
    refused(
        await world.client.post(f"{QUEUE}/{first['id']}/reject", json={"reason": "another"}), 409, "suggestion_state"
    )
    invalid(await world.client.post(f"{QUEUE}/{first['id']}/reject", json={}), "body.reason", "missing")

    world.act_as(member(owner, tenant, "owner"))
    second = (await world.client.post(SUGGESTIONS, json={"zone_id": zone, "name": unique("Prestige")})).json()
    r = await world.client.post(f"{SUGGESTIONS}/{second['id']}/withdraw")
    assert r.status_code == 200 and r.json()["status"] == "withdrawn", r.text
    r = await world.client.post(f"{SUGGESTIONS}/{second['id']}/withdraw")
    assert r.status_code == 200, r.text
    refused(await world.client.post(f"{SUGGESTIONS}/{first['id']}/withdraw"), 409, "suggestion_state")


async def test_who_may_suggest_and_who_may_decide(world):
    owner, tenant, zone, _ = await a_published_zone(world)
    body = {"zone_id": zone, "name": unique("BS")}
    viewer, _ = await fleet(world)
    world.act_as(member(viewer, tenant, "viewer"))
    refused(await world.client.post(SUGGESTIONS, json=body), 403, "permission_denied")

    stranger, other = await fleet(world)
    world.act_as(member(stranger, other, "owner"))
    refused(await world.client.post(SUGGESTIONS, json=body), 404, "zone_not_found")
    refused(await world.client.get(f"/fleet/zones/{zone}/stage-candidates"), 404, "zone_not_found")

    world.act_as(member(owner, tenant, "owner"))
    made = (await world.client.post(SUGGESTIONS, json=body)).json()
    world.act_as(member(stranger, other, "owner"))
    refused(await world.client.post(f"{SUGGESTIONS}/{made['id']}/withdraw"), 404, "suggestion_not_found")
    assert all(s["id"] != made["id"] for s in (await world.client.get(SUGGESTIONS)).json()["items"])

    for actor in (staff(await staff_user(world, "finance"), "finance"), member(owner, tenant, "owner")):
        world.act_as(actor)
        approve = {"stage_id": None, "name": body["name"], "aliases": []}
        refused(await world.client.post(f"{QUEUE}/{made['id']}/approve", json=approve), 403, "permission_denied")
        refused(await world.client.get(STAGES), 403, "permission_denied")


async def test_staff_enter_a_name_from_customers_and_keep_it(world):
    world.act_as(staff(await staff_user(world, "ops"), "ops"))
    lat, lon = somewhere()
    name = unique("Archives")
    body = {
        "name": name,
        "aliases": ["Archives Stage"],
        "lat": lat,
        "lon": lon,
        "source": "customer",
        "reason": "three conductors on the Thika Road route",
    }
    r = await world.client.post(STAGES, json=body)
    assert r.status_code == 201, r.text
    stage = r.json()
    assert stage["version"] == 1 and stage["radius_m"] == 100, r.text
    refused(await world.client.post(STAGES, json={**body, "aliases": []}), 409, "stage_exists")
    refused(await world.client.post(STAGES, json={**body, "name": "Call 0712345678"}), 400, "name_invalid")
    invalid(await world.client.post(STAGES, json={**body, "source": "owner"}), "body.source", "literal_error")
    invalid(await world.client.post(STAGES, json={**body, "radius_m": 900}), "body.radius_m", "less_than_equal")
    invalid(
        await world.client.post(STAGES, json={**body, "tenant_id": str(uuid4())}), "body.tenant_id", "extra_forbidden"
    )

    r = await world.client.get(STAGES, params={"q": name.split()[1], "limit": 5})
    assert [s["id"] for s in r.json()["items"]] == [stage["id"]] and r.json()["total"] == 1, r.text
    r = await world.client.get(STAGES, params={"near_lat": lat, "near_lon": lon, "within_m": 50})
    assert stage["id"] in [s["id"] for s in r.json()["items"]], r.text
    refused(await world.client.get(STAGES, params={"near_lat": lat}), 400, "filter_invalid")

    edit = {k: body[k] for k in ("aliases", "lat", "lon")} | {"name": name, "radius_m": 120, "reason": "wider"}
    r = await world.client.put(f"{STAGES}/{stage['id']}", json={**edit, "version": 1})
    assert r.status_code == 200 and r.json()["version"] == 2, r.text
    refused(
        await world.client.put(f"{STAGES}/{stage['id']}", json={**edit, "radius_m": 130, "version": 1}),
        409,
        "version_conflict",
    )
    invalid(await world.client.put(f"{STAGES}/{stage['id']}", json={**edit}), "body.version", "missing")
    r = await world.client.post(
        f"{STAGES}/{stage['id']}/status", json={"version": 2, "status": "retired", "reason": "moved"}
    )
    assert r.status_code == 200 and r.json()["status"] == "retired", r.text
    r = await world.client.get(f"{STAGES}/{stage['id']}/history")
    assert [v["change"] for v in r.json()["items"]] == ["retired", "edited", "created"], r.text
    refused(await world.client.get(f"{STAGES}/{uuid4()}"), 404, "stage_not_found")

    r = await world.client.get("/staff/stage-candidates", params={"lat": lat, "lon": lon})
    assert r.status_code == 200, r.text


async def test_the_settings_take_platform_settings_and_a_step_up(world):
    ops = await staff_user(world, "ops")
    world.act_as(staff(ops, "ops"))
    r = await world.client.get("/staff/stage-settings")
    assert r.status_code == 200 and r.json()["candidates_within_m"] >= 50, r.text
    current = {k: r.json()[k] for k in ("candidates_within_m", "radius_default_m")}
    refused(await world.client.put("/staff/stage-settings", json=current), 403, "step_up_required")
    world.act_as(staff(ops, "ops", step_up=True))
    r = await world.client.put("/staff/stage-settings", json=current)
    assert r.status_code == 200 and r.json() | current == r.json(), r.text
    world.act_as(staff(BOOTSTRAP, "super", step_up=True))
    invalid(
        await world.client.put("/staff/stage-settings", json={**current, "candidates_within_m": 10}),
        "body.candidates_within_m",
        "greater_than_equal",
    )
