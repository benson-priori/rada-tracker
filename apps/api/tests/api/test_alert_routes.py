"""Alert HTTP exposure against the existing procedures and a disposable database."""

import base64
import json
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from rada.alerts.notices import Notices
from tests.api.test_fleet_routes import new_plate
from tests.api.world import BOOTSTRAP, fleet, member, new_phone, refused, sign_in, staff, staff_user

AT = datetime(2026, 10, 24, 6, tzinfo=UTC)


async def ready_fleet(world, admin):
    owner, tenant = await fleet(world)
    await admin.execute(
        "insert into billing.subscriptions(tenant_id, from_at, package_code, kind, applies_on, set_by)"
        " values ($1, now(), 'premium', 'other', billing.day_of(now()), $2)",
        tenant,
        BOOTSTRAP,
    )
    return owner, tenant


async def raised(worker_db, admin, tenant, *, vehicle=None):
    result = await Notices(worker_db).raise_alert(
        tenant,
        "device_silent",
        "warning",
        f"http-test:{uuid4()}",
        "Check the tracker",
        "A test tracker needs review",
        vehicle=vehicle,
        payload={"internal_marker": "private-test-value"},
        notify=False,
    )
    await admin.execute("update alerts.alerts set raised_at=$2, last_seen_at=$2 where id=$1", result.alert_id, AT)
    return result.alert_id


async def test_alerts_require_a_session_and_the_fleets_membership(world, admin):
    refused(await world.client.get("/alerts"), 401, "unauthenticated")
    owner, tenant = await ready_fleet(world, admin)
    _, other = await ready_fleet(world, admin)
    world.act_as(member(owner, other, "owner"))
    refused(await world.client.get("/alerts"), 403, "not_a_member")
    world.act_as(staff(await staff_user(world, "support"), "support"))
    refused(await world.client.get("/alerts"), 403, "permission_denied")
    world.act_as(member(owner, tenant, "owner"))
    assert (await world.client.get("/alerts")).json() == {"items": [], "next_cursor": None}


async def test_keyset_pages_do_not_repeat_rows_or_expose_internal_payload(world, admin, worker_db):
    owner, tenant = await ready_fleet(world, admin)
    ids = {str(await raised(worker_db, admin, tenant)) for _ in range(3)}
    _, other = await ready_fleet(world, admin)
    theirs = await raised(worker_db, admin, other)
    world.act_as(member(owner, tenant, "owner"))
    first = await world.client.get("/alerts", params={"limit": 2, "status": "open"})
    assert first.status_code == 200, first.text
    body = first.json()
    assert len(body["items"]) == 2 and body["next_cursor"]
    second = await world.client.get("/alerts", params={"limit": 2, "status": "open", "cursor": body["next_cursor"]})
    assert second.status_code == 200, second.text
    rest = second.json()
    assert len(rest["items"]) == 1 and rest["next_cursor"] is None
    assert {row["id"] for row in body["items"] + rest["items"]} == ids
    assert str(theirs) not in first.text + second.text
    for row in body["items"]:
        assert not {"tenant_id", "payload", "acknowledged_by", "resolved_by"} & row.keys()
    assert "private-test-value" not in first.text


@pytest.mark.parametrize(
    "query",
    [
        {"limit": 0},
        {"limit": 101},
        {"cursor": "not-json"},
        {"cursor": "x" * 257},
        {"status": "invented"},
        {"since": "2026-10-24T06:00:00"},
        {"tenant_id": str(uuid4())},
        {"q": "unsupported-search"},
    ],
)
async def test_alert_queries_are_bounded_and_reject_undeclared_filters(world, admin, query):
    owner, tenant = await ready_fleet(world, admin)
    world.act_as(member(owner, tenant, "owner"))
    response = await world.client.get("/alerts", params=query)
    assert response.status_code == 400, response.text
    assert response.json()["error"]["request_id"]


async def test_cursor_contents_never_change_the_tenant_scope(world, admin, worker_db):
    owner, tenant = await ready_fleet(world, admin)
    own = await raised(worker_db, admin, tenant)
    _, other = await ready_fleet(world, admin)
    theirs = await raised(worker_db, admin, other)
    world.act_as(member(owner, tenant, "owner"))
    encoded = (
        base64.urlsafe_b64encode(json.dumps({"at": AT.isoformat(), "id": str(theirs)}).encode()).decode().rstrip("=")
    )
    response = await world.client.get("/alerts", params={"cursor": encoded})
    assert response.status_code == 200, response.text
    assert {row["id"] for row in response.json()["items"]} <= {str(own)}
    assert str(theirs) not in response.text


async def test_acknowledgement_uses_server_identity_and_is_idempotent(world, admin, worker_db):
    owner, tenant = await ready_fleet(world, admin)
    alert = await raised(worker_db, admin, tenant)
    world.act_as(member(owner, tenant, "owner"))
    path = f"/alerts/{alert}/acknowledge"
    refused(await world.client.post(path, json={"status": "resolved", "actor": str(uuid4())}), 400, "invalid")
    first = await world.client.post(path)
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "acknowledged" and first.json()["acknowledged_at"]
    assert (await world.client.post(path, json={})).json() == first.json()
    assert (
        await admin.fetchval("select count(*) from audit.log where tenant=$1 and what='alerts.acknowledge'", tenant)
        == 1
    )
    world.act_as(member(owner, tenant, "viewer"))
    refused(await world.client.post(path), 403, "permission_denied")
    _, other = await ready_fleet(world, admin)
    theirs = await raised(worker_db, admin, other)
    world.act_as(member(owner, tenant, "owner"))
    refused(await world.client.post(f"/alerts/{theirs}/acknowledge"), 404, "alert_not_found")


async def test_scoped_members_never_see_or_acknowledge_another_vehicle(world, admin, worker_db):
    owner, tenant = await ready_fleet(world, admin)
    store = world.app.state.services.fleet
    own = await store.vehicle_create(owner, tenant, new_plate())
    other = await store.vehicle_create(owner, tenant, new_plate())
    scoped = await world.users.user_create(BOOTSTRAP, "owner_user", new_phone(), None, "Scoped member", None)
    await admin.execute(
        "insert into tenancy.memberships(tenant_id, user_id, role, vehicle_scope) values ($1, $2, 'member', $3)",
        tenant,
        scoped,
        [own.plate],
    )
    mine = await raised(worker_db, admin, tenant, vehicle=own.id)
    theirs = await raised(worker_db, admin, tenant, vehicle=other.id)
    await raised(worker_db, admin, tenant)
    world.act_as(member(scoped, tenant, "member"))
    response = await world.client.get("/alerts")
    assert response.status_code == 200, response.text
    assert [row["id"] for row in response.json()["items"]] == [str(mine)]
    refused(await world.client.post(f"/alerts/{theirs}/acknowledge"), 404, "alert_not_found")


async def test_real_otp_session_reaches_alerts_without_an_actor_override(world, admin, worker_db):
    owner, tenant = await ready_fleet(world, admin)
    alert = await raised(worker_db, admin, tenant)
    user = await world.users.user_get(BOOTSTRAP, owner)
    assert user.email is not None
    headers = await sign_in(world, user.email)
    headers["X-Rada-Tenant"] = str(tenant)
    response = await world.client.get("/alerts", headers=headers)
    assert response.status_code == 200, response.text
    assert [row["id"] for row in response.json()["items"]] == [str(alert)]
    response = await world.client.post(f"/alerts/{alert}/acknowledge", headers=headers, json={})
    assert response.status_code == 200 and response.json()["status"] == "acknowledged"
    _, other = await ready_fleet(world, admin)
    denied = await world.client.get("/alerts", headers={**headers, "X-Rada-Tenant": str(other)})
    assert denied.status_code == 403


async def test_a_resolved_alert_cannot_be_acknowledged_again(world, admin, worker_db):
    owner, tenant = await ready_fleet(world, admin)
    alert = await raised(worker_db, admin, tenant)
    await world.app.state.services.alerts.resolve(owner, tenant, alert, "Checked")
    world.act_as(member(owner, tenant, "owner"))
    refused(await world.client.post(f"/alerts/{alert}/acknowledge", json={}), 409, "alert_state")
