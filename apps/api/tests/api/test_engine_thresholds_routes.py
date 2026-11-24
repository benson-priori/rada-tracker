"""The staff routes over the trip state machine's thresholds, through `create_app` against the published procedures,
with a seeded actor in place of the bearer token: the versions newest first and paged, a change over the version read,
a stale or refused change as the client sees it, and each gate (the permission, held by a super only, and the step-up
on a change). The thresholds are shared by every test on the database, so a test that changes them sets them back."""

from contextlib import asynccontextmanager
from uuid import uuid4

from rada.identity.actor import Actor
from tests.api.world import BOOTSTRAP, fleet, invalid, member, refused, staff, staff_user

THRESHOLDS = "/staff/engine-thresholds"
CHANGED = {"version", "min_sats", "max_hdop", "note", "created_by", "created_at"}


def kept(version: dict) -> dict:
    return {k: v for k, v in version.items() if k not in CHANGED}


async def in_force(world) -> dict:
    r = await world.client.get(THRESHOLDS, params={"limit": 1})
    assert r.status_code == 200, r.text
    return r.json()["items"][0]


@asynccontextmanager
async def restoring(world):
    before = await in_force(world)
    try:
        yield before
    finally:
        now = await in_force(world)
        back = {k: before[k] for k in ("min_sats", "max_hdop")}
        r = await world.client.patch(THRESHOLDS, json={"expected_version": now["version"], "changes": back})
        assert r.status_code == 200, r.text


async def test_a_stepped_up_super_sets_over_the_version_read_and_a_stale_change_is_refused(world):
    world.act_as(staff(BOOTSTRAP, "super", step_up=True))
    async with restoring(world) as read:
        v = read["version"]
        change = {"expected_version": v, "changes": {"min_sats": read["min_sats"] + 1, "max_hdop": 2.5}, "note": "test"}
        r = await world.client.patch(THRESHOLDS, json=change)
        assert (r.status_code, r.json()) == (200, {"version": v + 1, "changed": True}), r.text

        refused(await world.client.patch(THRESHOLDS, json=change), 409, "thresholds_stale")
        same = await world.client.patch(THRESHOLDS, json=change | {"expected_version": v + 1})
        assert same.json() == {"version": v + 1, "changed": False}, same.text

        page = (await world.client.get(THRESHOLDS, params={"limit": 1})).json()
        (now,) = page["items"]
        assert (now["min_sats"], now["max_hdop"], now["note"]) == (read["min_sats"] + 1, 2.5, "test")
        assert now["created_by"] == str(BOOTSTRAP) and page["next_before"] == v + 1
        assert kept(now) == kept(read)
        older = (await world.client.get(THRESHOLDS, params={"before": v + 1, "limit": 1})).json()
        assert older["items"][0] == read


async def test_a_value_out_of_range_is_refused_by_the_database_and_a_malformed_change_here(world):
    world.act_as(staff(BOOTSTRAP, "super", step_up=True))
    before = await in_force(world)
    v = before["version"]
    for changes in ({"min_sats": 4.5}, {"min_sats": -1}, {"min_sats": None}, {"max_hdop": 0.1}):
        r = await world.client.patch(THRESHOLDS, json={"expected_version": v, "changes": changes})
        refused(r, 400, "thresholds_invalid")
    invalid(
        await world.client.patch(THRESHOLDS, json={"expected_version": v, "changes": {"version": 9}}),
        "body.changes.version.[key]",
        "literal_error",
    )
    invalid(
        await world.client.patch(THRESHOLDS, json={"expected_version": v, "changes": {}}), "body.changes", "too_short"
    )
    invalid(
        await world.client.patch(THRESHOLDS, json={"expected_version": v, "changes": {"min_sats": True}}),
        "body.changes.min_sats.int",
        "int_type",
    )
    nan = await world.client.patch(
        THRESHOLDS,
        content=f'{{"expected_version": {v}, "changes": {{"jump_kmh": NaN}}}}',
        headers={"Content-Type": "application/json"},
    )
    assert nan.status_code == 400 and nan.json()["error"]["code"] == "invalid", nan.text
    invalid(
        await world.client.patch(THRESHOLDS, json={"expected_version": v, "changes": {"min_sats": 5}, "note": ""}),
        "body.note",
        "string_too_short",
    )
    invalid(await world.client.get(THRESHOLDS, params={"limit": 101}), "query.limit", "less_than_equal")
    for changes in ({"norm_band_hours": [9, 7]}, {"norm_band_hours": [24]}, {"norm_min_trips": 0}):
        r = await world.client.patch(THRESHOLDS, json={"expected_version": v, "changes": changes})
        refused(r, 400, "thresholds_invalid")
    for changes in ({"min_sats": [5]}, {"norm_band_hours": 7}, {"norm_band_hours": []}, {"norm_band_hours": [7.5]}):
        r = await world.client.patch(THRESHOLDS, json={"expected_version": v, "changes": changes})
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid", (changes, r.text)
    assert await in_force(world) == before


async def test_the_usual_trip_bands_take_a_list_of_hours(world):
    world.act_as(staff(BOOTSTRAP, "super", step_up=True))
    read = await in_force(world)
    assert isinstance(read["norm_band_hours"], list) and isinstance(read["norm_min_trips"], int), read
    same = {"norm_band_hours": read["norm_band_hours"], "norm_min_trips": read["norm_min_trips"]}
    r = await world.client.patch(THRESHOLDS, json={"expected_version": read["version"], "changes": same})
    assert r.json() == {"version": read["version"], "changed": False}, r.text


async def test_only_a_super_reaches_the_thresholds_and_a_change_needs_a_step_up(world):
    owner, tenant = await fleet(world)
    change = {"expected_version": 1, "changes": {"min_sats": 5}}
    for actor in (
        staff(await staff_user(world, "ops"), "ops", step_up=True),
        staff(await staff_user(world, "finance"), "finance", step_up=True),
        staff(await staff_user(world, "support"), "support", step_up=True),
        member(owner, tenant, "owner"),
        Actor(user_id=owner, kind="owner_user", session_id=uuid4()),
    ):
        world.act_as(actor)
        refused(await world.client.get(THRESHOLDS), 403, "permission_denied")
        refused(await world.client.patch(THRESHOLDS, json=change), 403, "permission_denied")

    world.act_as(staff(BOOTSTRAP, "super"))
    assert (await world.client.get(THRESHOLDS)).status_code == 200
    refused(await world.client.patch(THRESHOLDS, json=change), 403, "step_up_required")
    world.act_as(None)
    refused(await world.client.get(THRESHOLDS), 401, "unauthenticated")
    refused(await world.client.patch(THRESHOLDS, json=change), 401, "unauthenticated")
