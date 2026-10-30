"""The staff SMS wording routes through `create_app` against the published procedures, with a seeded actor in place of
the bearer token: the list, a save over the version read, the history, a revert to the seed, each refused text as the
client sees it, and each gate (the permission, the step-up, cooling and the 72 hours on a guarded wording). The
wordings are shared by every test on the database, so each test puts back the seed of what it changed."""

import dataclasses
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from rada.adapters.sms.wording import CATALOGUE
from rada.identity.actor import Actor
from tests.api.world import fleet, invalid, member, refused, staff, staff_user

WORDINGS = "/staff/sms-wordings"
PLAIN = "alert.low_payment"
GUARDED = "billing.features_paused"


async def trusted(world, admin, role: str = "ops") -> Actor:
    """A staff member past the 72 hours a guarded wording asks for."""
    user = await staff_user(world, role)
    await admin.execute("update identity.users set trusted_from = now() - interval '73 hours' where id = $1", user)
    return staff(user, role, step_up=True)


async def current(world, key: str) -> dict:
    (row,) = [w for w in (await world.client.get(WORDINGS)).json()["items"] if w["key"] == key]
    return row


@asynccontextmanager
async def restoring(world, key: str):
    try:
        yield
    finally:
        row = await current(world, key)
        if row["text"] != row["seed"]:
            r = await world.client.post(f"{WORDINGS}/{key}/revert", json={"version": row["version"]})
            assert r.status_code == 200, r.text


async def test_ops_reads_every_wording_with_its_seed_and_placeholders(world, admin):
    world.act_as(await trusted(world, admin))
    r = await world.client.get(WORDINGS)
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert [w["key"] for w in items] == sorted(CATALOGUE)
    for w in items:
        wording = CATALOGUE[w["key"]]
        assert (w["seed"], w["placeholders"], w["guarded"]) == (
            wording.seed,
            list(wording.placeholders),
            wording.guarded,
        )
        assert w["version"] >= 1
    assert set(items[0]) == {"key", "text", "version", "guarded", "placeholders", "seed", "updated_at", "updated_by"}


async def test_a_save_is_versioned_kept_from_a_stale_editor_and_reverted_to_the_seed(world, admin):
    actor = await trusted(world, admin)
    world.act_as(actor)
    path = f"{WORDINGS}/{PLAIN}"
    async with restoring(world, PLAIN):
        read = (await current(world, PLAIN))["version"]
        text = "Rada payment: {title}. {body}"
        r = await world.client.put(path, json={"text": text, "version": read})
        assert r.status_code == 200, r.text
        saved = r.json()
        assert (saved["text"], saved["version"], saved["updated_by"]) == (text, read + 1, str(actor.user_id))

        again = await world.client.put(path, json={"text": text, "version": read})
        assert again.json() == saved, again.text
        refused(
            await world.client.put(path, json={"text": "Rada note: {title}. {body}", "version": read}),
            409,
            "stale_version",
        )

        history = (await world.client.get(f"{path}/history", params={"limit": 1})).json()
        assert [v["version"] for v in history["items"]] == [read + 1] and history["next_before"] == read + 1
        older = (await world.client.get(f"{path}/history", params={"before": read + 1})).json()
        assert older["items"][0]["version"] == read and older["next_before"] is None
        assert older["items"][-1]["version"] == 1 and older["items"][-1]["updated_by"] is None

        r = await world.client.post(f"{path}/revert", json={"version": read + 1})
        assert (r.json()["text"], r.json()["version"]) == (CATALOGUE[PLAIN].seed, read + 2), r.text


async def test_a_refused_text_names_the_rule_and_writes_nothing(world, admin):
    world.act_as(await trusted(world, admin))
    before = await current(world, PLAIN)
    path = f"{WORDINGS}/{PLAIN}"
    version = before["version"]
    invalid(
        await world.client.put(path, json={"text": "Pay now: {title}. {body}", "version": version}),
        "body.text",
        "opening_not_rada",
    )
    invalid(
        await world.client.put(path, json={"text": "Rada: {title}.", "version": version}),
        "body.text",
        "placeholders_changed",
    )
    invalid(
        await world.client.put(path, json={"text": "Rada: {title}. Dial *334# {body}", "version": version}),
        "body.text",
        "number",
    )
    invalid(
        await world.client.put(path, json={"text": "Rada: {title}. {body}", "version": version, "guarded": False}),
        "body.guarded",
        "extra_forbidden",
    )
    invalid(
        await world.client.put(path, json={"text": "Rada: {title}. {body}", "version": 0}),
        "body.version",
        "greater_than_equal",
    )
    invalid(await world.client.get(f"{WORDINGS}/Alert.x/history"), "path.key", "string_pattern_mismatch")
    refused(
        await world.client.put(f"{WORDINGS}/alert.unknown", json={"text": "Rada: x", "version": 1}),
        404,
        "wording_not_found",
    )
    refused(await world.client.post(f"{WORDINGS}/alert.unknown/revert", json={"version": 1}), 404, "wording_not_found")
    refused(await world.client.get(f"{WORDINGS}/alert.unknown/history"), 404, "wording_not_found")
    assert await current(world, PLAIN) == before


def guarded_writes(world, on: bool) -> None:
    rt = world.app.state.security
    rt.settings = rt.settings.model_copy(update={"sms_wording_guarded_writes": on})


async def test_a_guarded_wording_is_refused_before_the_database_while_guarded_writes_are_off(world, admin):
    """The default. A caller inside its first 72 hours is refused here too, with this code rather than the database's
    `staff_untrusted`, so the procedure is never reached. Unguarded wordings stay editable."""
    path = f"{WORDINGS}/{GUARDED}"
    text = CATALOGUE[GUARDED].seed.replace("is on Basic", "stays on Basic")
    ops = await trusted(world, admin)
    world.act_as(ops)
    before = await current(world, GUARDED)
    for caller in (ops, staff(await staff_user(world, "ops"), "ops", step_up=True)):
        world.act_as(caller)
        put = await world.client.put(path, json={"text": text, "version": before["version"]})
        refused(put, 403, "guarded_writes_off")
        revert = await world.client.post(f"{path}/revert", json={"version": before["version"]})
        refused(revert, 403, "guarded_writes_off")

    world.act_as(ops)
    assert await current(world, GUARDED) == before
    async with restoring(world, PLAIN):
        plain = {"text": "Rada payment: {title}. {body}", "version": (await current(world, PLAIN))["version"]}
        r = await world.client.put(f"{WORDINGS}/{PLAIN}", json=plain)
        assert r.status_code == 200, r.text


async def test_a_guarded_wording_needs_a_trusted_caller_out_of_cooling(world, admin):
    guarded_writes(world, True)
    path = f"{WORDINGS}/{GUARDED}"
    text = CATALOGUE[GUARDED].seed.replace("is on Basic", "stays on Basic")
    ops = await trusted(world, admin)
    world.act_as(ops)
    version = (await current(world, GUARDED))["version"]

    world.act_as(dataclasses.replace(ops, cooling_until=datetime.now(UTC) + timedelta(hours=1)))
    refused(await world.client.put(path, json={"text": text, "version": version}), 403, "cooling_period")
    refused(await world.client.post(f"{path}/revert", json={"version": version}), 403, "cooling_period")
    world.act_as(staff(await staff_user(world, "ops"), "ops", step_up=True))
    refused(await world.client.put(path, json={"text": text, "version": version}), 403, "staff_untrusted")
    world.act_as(staff(ops.user_id, "ops"))
    refused(await world.client.put(path, json={"text": text, "version": version}), 403, "step_up_required")
    refused(await world.client.post(f"{path}/revert", json={"version": version}), 403, "step_up_required")

    world.act_as(ops)
    async with restoring(world, GUARDED):
        r = await world.client.put(path, json={"text": text, "version": version})
        assert (r.json()["text"], r.json()["guarded"]) == (text, True), r.text


async def test_only_staff_with_platform_settings_reach_the_wordings(world):
    owner, tenant = await fleet(world)
    path = f"{WORDINGS}/{PLAIN}"
    calls = [
        ("GET", WORDINGS, None),
        ("GET", f"{path}/history", None),
        ("PUT", path, {"text": "Rada: {title}. {body}", "version": 1}),
        ("POST", f"{path}/revert", {"version": 1}),
    ]
    for actor in (
        staff(await staff_user(world, "support"), "support", step_up=True),
        staff(await staff_user(world, "finance"), "finance", step_up=True),
        member(owner, tenant, "owner"),
        Actor(user_id=owner, kind="owner_user", session_id=uuid4()),
    ):
        world.act_as(actor)
        for method, url, body in calls:
            refused(await world.client.request(method, url, json=body), 403, "permission_denied")
    world.act_as(None)
    for method, url, body in calls:
        refused(await world.client.request(method, url, json=body), 401, "unauthenticated")
