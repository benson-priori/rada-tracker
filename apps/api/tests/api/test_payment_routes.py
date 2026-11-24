"""Money routes through `create_app` against the published procedures, with a seeded actor in place of the bearer
token: the day's hesabu, the cash hand-in and its version, the unmatched payments and placing one on a trip by hand,
each gate (wrong fleet, staff, no fleet, a role without the permission, a vehicle scope, a package without payments)
and each refused input. What the figures add up to is pgTAP's (`db/tests/payments`)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from rada.core.opday import operating_day
from rada.identity.actor import Actor, Membership
from tests.api.test_fleet_routes import added
from tests.api.test_trips_routes import basic
from tests.api.world import BOOTSTRAP, fleet, invalid, member, new_phone, refused, staff, staff_user, stepped

HESABU = "/payments/hesabu"
UNMATCHED = "/payments/unmatched"


def cash(vehicle: dict) -> str:
    return f"/payments/vehicles/{vehicle['id']}/cash-handin"


def today() -> str:
    return str(operating_day(datetime.now(UTC)))


async def trip(admin, tenant, vehicle: dict, started: datetime) -> str:
    found = await admin.fetchval(
        "insert into trips.trips(tenant_id, vehicle_id, status, started_at, ended_at, route_key, close_reason,"
        " operating_day) values ($1, $2, 'done', $3, $4, 'alpha-bravo', 'arrived', $5) returning id",
        tenant,
        vehicle["id"],
        started,
        started + timedelta(minutes=40),
        operating_day(started),
    )
    return str(found)


async def unplaced(admin, tenant, vehicle: dict, at: datetime, amount: int = 2500) -> str:
    found = await admin.fetchval(
        "insert into payments.payments(tenant_id, trans_id, source, amount_cents, trans_time, operating_day,"
        " vehicle_id, state, reason, payer_masked) values ($1, $2, 'daraja_c2b', $3, $4, $5, $6, 'unmatched',"
        " 'no trip found', '2547****5678') returning id",
        tenant,
        f"QG{uuid4().hex[:8].upper()}",
        amount,
        at,
        operating_day(at),
        vehicle["id"],
    )
    return str(found)


async def test_an_owner_reads_the_hesabu_and_records_cash_against_its_version(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    v = await added(world)
    day = {"day": today()}

    r = await world.client.get(HESABU)
    assert r.status_code == 200, r.text
    assert r.json()["day"] == today()
    (row,) = r.json()["items"]
    assert row == {
        "vehicle_id": v["id"], "plate": v["plate"], "trips": 0, "expected_cents": 0, "mpesa_cents": 0,
        "cash_cents": 0, "variance_cents": 0,
    }  # fmt: skip

    r = await world.client.get(cash(v), params=day)
    assert r.status_code == 200 and r.json() is None, r.text
    r = await world.client.put(cash(v), params=day, json={"amount_cents": 12345, "note": "Driver", "version": None})
    assert r.status_code == 200, r.text
    saved = r.json()
    assert (saved["amount_cents"], saved["note"], saved["version"], saved["plate"]) == (12345, "Driver", 1, v["plate"])
    assert (saved["operating_day"], saved["by_user"]) == (today(), str(owner))
    assert "tenant_id" not in saved

    stale = {"amount_cents": 99, "note": None, "version": None}
    refused(await world.client.put(cash(v), params=day, json=stale), 409, "cash_handin_version")
    refused(await world.client.put(cash(v), params=day, json=stale | {"version": 7}), 409, "cash_handin_version")
    r = await world.client.put(cash(v), params=day, json={"amount_cents": 12400, "note": None, "version": 1})
    assert r.status_code == 200 and r.json()["version"] == 2, r.text
    assert (await world.client.get(cash(v), params=day)).json()["amount_cents"] == 12400
    assert (await world.client.get(HESABU, params=day)).json()["items"][0]["cash_cents"] == 12400

    old = {"day": str(operating_day(datetime.now(UTC)) - timedelta(days=40))}
    refused(await world.client.put(cash(v), params=old, json=stale), 400, "day_invalid")
    refused(await world.client.get(cash({"id": str(uuid4())}), params=day), 404, "vehicle_not_found")


async def test_an_owner_places_an_unmatched_payment_on_the_trip_it_was_made_on(world, admin):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    v = await added(world)
    started = datetime.now(UTC) - timedelta(hours=3)
    on_trip = await trip(admin, tenant, v, started)
    payment = await unplaced(admin, tenant, v, started + timedelta(minutes=20))
    elsewhere = await unplaced(admin, tenant, v, started + timedelta(hours=2), amount=4000)

    r = await world.client.get(UNMATCHED)
    assert r.status_code == 200, r.text
    listed = {p["id"]: p for p in r.json()["items"]}
    assert set(listed) == {payment, elsewhere}
    assert r.json()["total"] == 2
    r = await world.client.get(UNMATCHED, params={"limit": 1, "offset": 1})
    assert ([p["id"] for p in r.json()["items"]], r.json()["total"]) == ([payment], 2)
    r = await world.client.get(UNMATCHED, params={"q": listed[payment]["plate"].replace(" ", "").lower()})
    assert r.json()["total"] == 2
    r = await world.client.get(UNMATCHED, params={"q": "no such money"})
    assert (r.json()["items"], r.json()["total"]) == ([], 0)
    one = listed[payment]
    assert (one["amount_cents"], one["state"], one["plate"], one["payer_masked"]) == (
        2500,
        "unmatched",
        v["plate"],
        "2547****5678",
    )
    assert "tenant_id" not in one and "source" not in one

    body = {"trip_id": on_trip, "reason": "The driver showed the M-Pesa message"}
    r = await world.client.post(f"/payments/{payment}/assign", json=body)
    assert r.status_code == 200, r.text
    assert (r.json()["state"], r.json()["trip_id"], r.json()["reason"]) == ("assigned", on_trip, body["reason"])
    refused(await world.client.post(f"/payments/{payment}/assign", json=body), 409, "payment_state")
    refused(await world.client.post(f"/payments/{elsewhere}/assign", json=body), 409, "payment_time_outside_trip")
    refused(await world.client.post(f"/payments/{uuid4()}/assign", json=body), 404, "payment_not_found")
    refused(
        await world.client.post(f"/payments/{elsewhere}/assign", json=body | {"trip_id": str(uuid4())}),
        404,
        "trip_not_found",
    )
    assert [p["id"] for p in (await world.client.get(UNMATCHED)).json()["items"]] == [elsewhere]


async def test_payment_routes_reach_only_the_actors_own_fleet_and_permissions(world, admin):
    owner_a, tenant_a = await fleet(world)
    owner_b, tenant_b = await fleet(world)
    world.act_as(member(owner_a, tenant_a, "owner"))
    v = await added(world)
    unscoped = await added(world)
    payment = await unplaced(admin, tenant_a, v, datetime.now(UTC) - timedelta(hours=1))
    day = {"day": today()}
    reads = ((HESABU, {}), (UNMATCHED, {}), (cash(v), day))
    put = {"amount_cents": 100, "note": None, "version": None}
    assign = {"trip_id": str(uuid4()), "reason": "Checked"}

    world.act_as(member(owner_a, tenant_b, "owner"))
    for path, params in reads:
        refused(await world.client.get(path, params=params), 403, "not_a_member")
    world.act_as(member(owner_b, tenant_b, "owner"))
    refused(await world.client.get(cash(v), params=day), 404, "vehicle_not_found")
    refused(await world.client.put(cash(v), params=day, json=put), 404, "vehicle_not_found")
    refused(await world.client.post(f"/payments/{payment}/assign", json=assign), 404, "payment_not_found")
    assert (await world.client.get(UNMATCHED)).json() == {"items": [], "total": 0}

    world.act_as(member(owner_a, tenant_a, "viewer"))
    assert (await world.client.get(HESABU)).status_code == 200
    refused(await world.client.get(UNMATCHED), 403, "permission_denied")
    refused(await world.client.put(cash(v), params=day, json=put), 403, "permission_denied")
    refused(await world.client.post(f"/payments/{payment}/assign", json=assign), 403, "permission_denied")

    manager = await world.users.user_create(BOOTSTRAP, "owner_user", new_phone(), None, "Scoped Manager", None)
    await admin.execute(
        "insert into tenancy.memberships(tenant_id, user_id, role, vehicle_scope) values ($1, $2, 'manager', $3)",
        tenant_a,
        manager,
        [v["plate"]],
    )
    world.act_as(
        Actor(
            user_id=manager,
            kind="owner_user",
            session_id=uuid4(),
            tenant_id=tenant_a,
            role="manager",
            memberships=(Membership(tenant_a, "manager", frozenset({v["plate"]})),),
            stepped_up_until=stepped(),
        )
    )
    refused(await world.client.get(UNMATCHED), 403, "permission_denied")
    refused(await world.client.post(f"/payments/{payment}/assign", json=assign), 403, "permission_denied")
    r = await world.client.get(HESABU)
    assert r.status_code == 200, r.text
    assert ([row["plate"] for row in r.json()["items"]], r.json()["total"]) == ([v["plate"]], 1)
    r = await world.client.get(HESABU, params={"q": unscoped["plate"]})
    assert (r.json()["items"], r.json()["total"]) == ([], 0)
    refused(await world.client.get(cash(unscoped), params=day), 404, "vehicle_not_found")
    refused(await world.client.put(cash(unscoped), params=day, json=put), 404, "vehicle_not_found")

    world.act_as(staff(await staff_user(world, "support"), "support"))
    for path, params in reads:
        refused(await world.client.get(path, params=params), 403, "permission_denied")
    world.act_as(Actor(user_id=owner_a, kind="owner_user", session_id=uuid4()))
    for path, params in reads:
        refused(await world.client.get(path, params=params), 403, "permission_denied")
    world.act_as(None)
    for path, params in reads:
        assert (await world.client.get(path, params=params)).status_code == 401
    assert (await world.client.put(cash(v), params=day, json=put)).status_code == 401


async def test_a_fleet_whose_package_has_no_payments_is_refused_its_money(world, admin):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    v = await added(world)
    started = datetime.now(UTC) - timedelta(hours=3)
    on_trip = await trip(admin, tenant, v, started)
    payment = await unplaced(admin, tenant, v, started + timedelta(minutes=20))
    await basic(admin, tenant)
    day = {"day": today()}
    refused(
        await world.client.post(f"/payments/{payment}/assign", json={"trip_id": on_trip, "reason": "Checked"}),
        403,
        "feature_off",
    )
    refused(await world.client.get(HESABU), 403, "feature_off")
    refused(await world.client.get(UNMATCHED), 403, "feature_off")
    refused(await world.client.get(cash(v), params=day), 403, "feature_off")
    refused(
        await world.client.put(cash(v), params=day, json={"amount_cents": 1, "note": None, "version": None}),
        403,
        "feature_off",
    )


async def test_payment_inputs_are_refused_where_the_client_can_see_them(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    v = await added(world)
    day = {"day": today()}
    good = {"amount_cents": 100, "note": None, "version": None}

    invalid(await world.client.get(HESABU, params={"day": "2026-02-30"}), "query.day", "date_from_datetime_parsing")
    invalid(await world.client.get(UNMATCHED, params={"limit": 0}), "query.limit", "greater_than_equal")
    invalid(await world.client.get(UNMATCHED, params={"limit": 501}), "query.limit", "less_than_equal")
    invalid(await world.client.get(cash(v)), "query.day", "missing")
    invalid(await world.client.get("/payments/vehicles/x/cash-handin", params=day), "path.vehicle_id", "uuid_parsing")
    invalid(await world.client.put(cash(v), json=good), "query.day", "missing")
    invalid(await world.client.put(cash(v), params=day, json=good | {"amount_cents": -1}), "body.amount_cents",
            "greater_than_equal")  # fmt: skip
    invalid(await world.client.put(cash(v), params=day, json=good | {"version": 0}), "body.version",
            "greater_than_equal")  # fmt: skip
    invalid(await world.client.put(cash(v), params=day, json={"amount_cents": 1, "version": None}), "body.note",
            "missing")  # fmt: skip
    invalid(await world.client.put(cash(v), params=day, json=good | {"by_user": str(owner)}), "body.by_user",
            "extra_forbidden")  # fmt: skip
    assign = f"/payments/{uuid4()}/assign"
    invalid(await world.client.post(assign, json={"trip_id": "x", "reason": "Checked"}), "body.trip_id", "uuid_parsing")
    invalid(await world.client.post(assign, json={"trip_id": str(uuid4())}), "body.reason", "missing")
    invalid(await world.client.post("/payments/x/assign", json={}), "path.payment_id", "uuid_parsing")
