"""A member's own alert switches, the alert detail and the staff's alert-rule thresholds, through `create_app` against
the published procedures with a seeded actor in place of the bearer token. The switches belong to the member of the
session in the fleet of the session: nothing in the path, query or body names another member or fleet, so one member
never reads or changes another's. The thresholds are shared by every test on the database, so a test that changes
them sets them back."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from rada.alerts.notices import Notices
from rada.identity.actor import Actor
from tests.api.test_alert_routes import ready_fleet
from tests.api.test_fleet_routes import new_plate
from tests.api.world import BOOTSTRAP, fleet, invalid, member, new_phone, refused, staff, staff_user

PREFERENCES = "/me/alert-preferences"
RULES = "/staff/alert-rules"
ALL_ON = {"idle_at_terminus": True, "tracker_silent": True}
IDLE_OFF = {"idle_at_terminus": False, "tracker_silent": True}
SINCE = datetime(2026, 11, 24, 8, 15, tzinfo=UTC)
THRESHOLDS = (
    "tracker_silent_minutes",
    "tracker_parked_minutes",
    "tracker_power_lost_volts",
    "idle_factor_pct",
    "idle_min_minutes",
    "idle_min_samples",
    "idle_lookback_days",
    "idle_day_start",
    "idle_day_end",
)


async def co_member(world, admin, tenant, role: str = "manager"):
    user = await world.users.user_create(BOOTSTRAP, "owner_user", new_phone(), None, "Co member", None)
    await admin.execute(
        "insert into tenancy.memberships(tenant_id, user_id, role) values ($1, $2, $3)", tenant, user, role
    )
    return user


async def idle_alert(worker_db, tenant, vehicle):
    result = await Notices(worker_db).raise_alert(
        tenant,
        "idle_at_terminus",
        "warning",
        f"idle_at_terminus:{uuid4()}",
        "KDA 123X idle at Kencom",
        "No trip since 11:15.",
        vehicle=vehicle,
        payload={"place": "Kencom", "since": SINCE.isoformat(), "usual_minutes": 10, "lat": -1.2864},
        notify=False,
    )
    return result.alert_id


async def muted(admin, tenant) -> list[tuple]:
    rows = await admin.fetch(
        "select user_id, kind from alerts.member_muted where tenant_id = $1 order by user_id, kind", tenant
    )
    return [tuple(r) for r in rows]


async def test_a_member_reads_and_sets_only_their_own_switches(world, admin):
    owner, tenant = await ready_fleet(world, admin)
    manager = await co_member(world, admin, tenant)
    _, elsewhere = await ready_fleet(world, admin)

    world.act_as(member(owner, tenant, "owner"))
    assert (await world.client.get(PREFERENCES)).json() == ALL_ON
    r = await world.client.put(PREFERENCES, json=IDLE_OFF)
    assert (r.status_code, r.json()) == (200, IDLE_OFF), r.text
    assert (await world.client.put(PREFERENCES, json=IDLE_OFF)).json() == IDLE_OFF
    audits = "select count(*) from audit.log where tenant = $1 and actor = $2 and what = 'alerts.preferences_set'"
    assert await admin.fetchval(audits, tenant, owner) == 1

    world.act_as(member(manager, tenant, "manager"))
    assert (await world.client.get(PREFERENCES)).json() == ALL_ON
    for smuggled in ({"user_id": str(owner)}, {"tenant_id": str(elsewhere)}, {"member": str(owner)}):
        r = await world.client.put(PREFERENCES, json=ALL_ON | smuggled)
        invalid(r, f"body.{next(iter(smuggled))}", "extra_forbidden")
    r = await world.client.put(PREFERENCES, params={"user_id": str(owner)}, json={**ALL_ON, "tracker_silent": False})
    assert r.status_code == 200, r.text
    assert await muted(admin, tenant) == sorted([(owner, "idle_at_terminus"), (manager, "tracker_silent")])

    world.act_as(member(owner, tenant, "owner"))
    assert (await world.client.get(PREFERENCES)).json() == IDLE_OFF
    world.act_as(member(owner, elsewhere, "owner"))
    refused(await world.client.get(PREFERENCES), 403, "not_a_member")
    refused(await world.client.put(PREFERENCES, json=ALL_ON), 403, "not_a_member")
    assert await muted(admin, elsewhere) == []


@pytest.mark.parametrize(
    ("body", "path", "kind"),
    [
        ({"idle_at_terminus": True}, "body.tracker_silent", "missing"),
        ({**ALL_ON, "tracker_silent": "false"}, "body.tracker_silent", "bool_type"),
        ({**ALL_ON, "tracker_silent": 0}, "body.tracker_silent", "bool_type"),
        ({**ALL_ON, "tracker_silent": None}, "body.tracker_silent", "bool_type"),
        ({**ALL_ON, "no_payment": False}, "body.no_payment", "extra_forbidden"),
    ],
)
async def test_every_switch_is_named_as_true_or_false_and_nothing_else(world, admin, body, path, kind):
    owner, tenant = await ready_fleet(world, admin)
    world.act_as(member(owner, tenant, "owner"))
    invalid(await world.client.put(PREFERENCES, json=body), path, kind)
    assert await muted(admin, tenant) == []


async def test_the_switches_need_a_session_in_a_fleet(world, admin):
    refused(await world.client.get(PREFERENCES), 401, "unauthenticated")
    refused(await world.client.put(PREFERENCES, json=ALL_ON), 401, "unauthenticated")
    world.act_as(staff(await staff_user(world, "ops"), "ops", step_up=True))
    refused(await world.client.get(PREFERENCES), 403, "permission_denied")
    refused(await world.client.put(PREFERENCES, json=ALL_ON), 403, "permission_denied")


async def test_a_kind_turned_off_leaves_the_list_and_still_opens_by_id_inside_the_fleet(world, admin, worker_db):
    owner, tenant = await ready_fleet(world, admin)
    vehicle = await world.app.state.services.fleet.vehicle_create(owner, tenant, new_plate())
    alert = await idle_alert(worker_db, tenant, vehicle.id)
    world.act_as(member(owner, tenant, "owner"))

    listed = await world.client.get("/alerts")
    assert [row["id"] for row in listed.json()["items"]] == [str(alert)], listed.text
    r = await world.client.get(f"/alerts/{alert}")
    assert r.status_code == 200, r.text
    detail = r.json()
    assert (detail["kind"], detail["vehicle_id"], detail["place"]) == ("idle_at_terminus", str(vehicle.id), "Kencom")
    assert datetime.fromisoformat(detail["since"]) == SINCE
    assert detail["reason"] is None
    assert not {"payload", "tenant_id", "usual_minutes", "lat"} & detail.keys()

    await world.client.put(PREFERENCES, json=IDLE_OFF)
    assert (await world.client.get("/alerts")).json()["items"] == []
    assert (await world.client.get(f"/alerts/{alert}")).json() == detail

    _, other = await ready_fleet(world, admin)
    theirs = await idle_alert(worker_db, other, None)
    refused(await world.client.get(f"/alerts/{theirs}"), 404, "alert_not_found")
    invalid(await world.client.get("/alerts/not-an-id"), "path.alert_id", "uuid_parsing")


async def test_a_silent_tracker_that_lost_power_says_so_and_keeps_the_reading_inside(world, admin, worker_db):
    owner, tenant = await ready_fleet(world, admin)
    raised = await Notices(worker_db).raise_alert(
        tenant,
        "tracker_silent",
        "warning",
        f"tracker_silent:{uuid4()}",
        "KDA 123X: tracker silent",
        "The tracker lost power. No position for over 30 minutes.",
        payload={"since": SINCE.isoformat(), "reason": "power_lost", "power_mv": 1165},
        notify=False,
    )
    world.act_as(member(owner, tenant, "owner"))

    r = await world.client.get(f"/alerts/{raised.alert_id}")
    assert r.status_code == 200, r.text
    assert (r.json()["reason"], datetime.fromisoformat(r.json()["since"])) == ("power_lost", SINCE)
    assert "power_mv" not in r.text
    assert [row["reason"] for row in (await world.client.get("/alerts")).json()["items"]] == ["power_lost"]


async def in_force(world) -> dict:
    r = await world.client.get(RULES)
    assert r.status_code == 200, r.text
    return r.json()


@asynccontextmanager
async def restoring(world):
    before = await in_force(world)
    try:
        yield before
    finally:
        now = await in_force(world)
        back = {k: before[k] for k in THRESHOLDS}
        r = await world.client.put(RULES, json={"expected_version": now["version"], **back})
        assert r.status_code == 200, r.text


def body(read: dict, **changes) -> dict:
    return {"expected_version": read["version"], **{k: read[k] for k in THRESHOLDS}, **changes}


async def test_a_stepped_up_super_sets_the_thresholds_over_the_version_read(world, admin):
    world.act_as(staff(BOOTSTRAP, "super", step_up=True))
    audits = "select count(*) from audit.log where actor = $1 and what = 'alerts.rules_set'"
    async with restoring(world) as read:
        v, before = read["version"], await admin.fetchval(audits, BOOTSTRAP)
        change = body(read, idle_factor_pct=read["idle_factor_pct"] + 50, idle_day_start="06:30")
        r = await world.client.put(RULES, json=change)
        assert r.status_code == 200, r.text
        now = r.json()
        assert (now["version"], now["idle_factor_pct"], now["idle_day_start"]) == (
            v + 1,
            read["idle_factor_pct"] + 50,
            "06:30",
        )
        assert now["updated_by"] == str(BOOTSTRAP)
        assert {k: now[k] for k in THRESHOLDS if k not in ("idle_factor_pct", "idle_day_start")} == {
            k: read[k] for k in THRESHOLDS if k not in ("idle_factor_pct", "idle_day_start")
        }
        again = await world.client.put(RULES, json=change)
        assert (again.status_code, again.json()["version"]) == (200, v + 1), again.text
        refused(await world.client.put(RULES, json=body(read, idle_factor_pct=300)), 409, "rules_stale")
        assert await admin.fetchval(audits, BOOTSTRAP) == before + 1
        assert await in_force(world) == now


@pytest.mark.parametrize(
    "changes",
    [
        {"tracker_silent_minutes": 5},
        {"tracker_silent_minutes": 200, "tracker_parked_minutes": 180},
        {"tracker_power_lost_volts": 0},
        {"tracker_power_lost_volts": 21},
        {"idle_factor_pct": 99},
        {"idle_min_samples": 2},
        {"idle_lookback_days": 91},
        {"idle_day_start": "20:00", "idle_day_end": "05:00"},
    ],
)
async def test_a_value_out_of_range_is_refused_by_the_database(world, changes):
    world.act_as(staff(BOOTSTRAP, "super", step_up=True))
    read = await in_force(world)
    refused(await world.client.put(RULES, json=body(read, **changes)), 400, "rules_invalid")
    assert await in_force(world) == read


@pytest.mark.parametrize(
    ("changes", "path", "kind"),
    [
        ({"idle_factor_pct": "200"}, "body.idle_factor_pct", "int_type"),
        ({"idle_factor_pct": True}, "body.idle_factor_pct", "int_type"),
        ({"idle_min_samples": 10.5}, "body.idle_min_samples", "int_type"),
        ({"idle_day_start": "5:00"}, "body.idle_day_start", "string_pattern_mismatch"),
        ({"idle_day_end": "24:00"}, "body.idle_day_end", "string_pattern_mismatch"),
        ({"rules_version": 9}, "body.rules_version", "extra_forbidden"),
        ({"updated_by": str(uuid4())}, "body.updated_by", "extra_forbidden"),
    ],
)
async def test_a_malformed_change_is_refused_before_the_database(world, changes, path, kind):
    world.act_as(staff(BOOTSTRAP, "super", step_up=True))
    read = await in_force(world)
    invalid(await world.client.put(RULES, json=body(read, **changes)), path, kind)
    missing = body(read)
    del missing["idle_day_end"]
    invalid(await world.client.put(RULES, json=missing), "body.idle_day_end", "missing")


async def test_only_platform_settings_staff_reach_the_thresholds_and_a_change_needs_a_step_up(world):
    owner, tenant = await fleet(world)
    world.act_as(staff(BOOTSTRAP, "super"))
    read = await in_force(world)
    change = body(read, idle_factor_pct=300)
    for actor in (
        staff(await staff_user(world, "finance"), "finance", step_up=True),
        staff(await staff_user(world, "support"), "support", step_up=True),
        member(owner, tenant, "owner"),
        Actor(user_id=owner, kind="owner_user", session_id=uuid4()),
    ):
        world.act_as(actor)
        refused(await world.client.get(RULES), 403, "permission_denied")
        refused(await world.client.put(RULES, json=change), 403, "permission_denied")

    ops = staff(await staff_user(world, "ops"), "ops")
    world.act_as(ops)
    assert (await world.client.get(RULES)).json() == read
    refused(await world.client.put(RULES, json=change), 403, "step_up_required")
    world.act_as(staff(BOOTSTRAP, "super"))
    refused(await world.client.put(RULES, json=change), 403, "step_up_required")
    world.act_as(None)
    refused(await world.client.get(RULES), 401, "unauthenticated")
    refused(await world.client.put(RULES, json=change), 401, "unauthenticated")
    world.act_as(staff(BOOTSTRAP, "super"))
    assert await in_force(world) == read
