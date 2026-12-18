"""Report routes through `create_app`. Against the published procedures: each gate and refusal as the client sees
it, a fresh fleet's empty days and export (the CSV is Premium's, set as `tap.mk_premium` does), and the per-user
export limit through a real sign-in. The figures themselves are the procedures' and are tested in SQL; a stand-in
store shows the routes pass them through unchanged, null money included, and stream the CSV page by page."""

import dataclasses
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

from rada.core.errors import Forbidden
from rada.core.opday import operating_day
from rada.identity.actor import Actor
from rada.reports.csv import BOM
from rada.reports.export import TripsExport
from rada.reports.models import ExportCursor, ExportPage, ExportRow, FleetDay, VehicleDay, VehicleDaysPage
from tests.api.world import BOOTSTRAP, fleet, invalid, member, refused, sign_in, staff, staff_user

HEADER = "Day,Plate,Started,Ended,From,To,Distance (km),Duration (min),Expected (KSh),Taken (KSh),Payments,Trip\r\n"
PAST = date(2026, 10, 1)


def today() -> date:
    return operating_day(datetime.now(UTC))


async def premium(admin, tenant) -> None:
    await admin.execute(
        "insert into billing.subscriptions(tenant_id, from_at, package_code, kind, applies_on, set_by)"
        " values ($1, now(), 'premium', 'other', billing.day_of(now()), $2)",
        tenant,
        BOOTSTRAP,
    )


async def test_a_fresh_fleet_reads_its_days_and_an_empty_export(world, admin):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    refused(await world.client.get("/reports/trips.csv", params={"to": str(PAST)}), 403, "feature_off")
    await premium(admin, tenant)
    world.act_as(member(owner, tenant, "owner"))
    r = await world.client.get("/reports/fleet-days", params={"days": 7})
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert sorted(i["day"] for i in items) == [str(today() - timedelta(days=n)) for n in range(6, -1, -1)]
    assert {(i["vehicles"], i["trips"], i["km_m"], i["km_source"], i["trip_km_m"]) for i in items} == {
        (0, 0, 0, None, 0)
    }
    r = await world.client.get("/reports/vehicle-days", params={"to": str(PAST), "days": 31})
    assert r.status_code == 200 and r.json() == {"items": [], "after_plate": None}, r.text
    r = await world.client.get("/reports/trips.csv", params={"to": str(PAST), "days": 31})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "text/csv; charset=utf-8"
    assert r.headers["content-disposition"] == 'attachment; filename="trips-2026-10-01-31d.csv"'
    assert r.headers["cache-control"] == "no-store"
    assert r.text == BOM + HEADER


async def test_report_routes_reach_only_the_actors_own_fleet(world):
    owner_a, tenant_a = await fleet(world)
    _, tenant_b = await fleet(world)
    paths = [
        ("/reports/first-days", {}),
        ("/reports/fleet-days", {}),
        ("/reports/vehicle-days", {}),
        ("/reports/trips.csv", {"to": str(PAST)}),
    ]
    world.act_as(member(owner_a, tenant_b, "owner"))
    for path, params in paths:
        refused(await world.client.get(path, params=params), 403, "not_a_member")
    world.act_as(staff(await staff_user(world, "support"), "support"))
    for path, params in paths:
        refused(await world.client.get(path, params=params), 403, "permission_denied")
    world.act_as(Actor(user_id=owner_a, kind="owner_user", session_id=uuid4()))
    for path, params in paths:
        refused(await world.client.get(path, params=params), 403, "permission_denied")


async def test_a_report_range_is_bounded_where_the_client_can_see_it(world, admin):
    owner, tenant = await fleet(world)
    await premium(admin, tenant)
    world.act_as(member(owner, tenant, "viewer"))
    invalid(await world.client.get("/reports/fleet-days", params={"days": 0}), "query.days", "greater_than_equal")
    invalid(await world.client.get("/reports/fleet-days", params={"days": 3661}), "query.days", "less_than_equal")
    invalid(await world.client.get("/reports/vehicle-days", params={"limit": 201}), "query.limit", "less_than_equal")
    long_plate = {"after_plate": "K" * 17}
    invalid(await world.client.get("/reports/vehicle-days", params=long_plate), "query.after_plate", "string_too_long")
    invalid(await world.client.get("/reports/trips.csv"), "query.to", "missing")
    ahead = str(today() + timedelta(days=2))
    refused(await world.client.get("/reports/fleet-days", params={"to": ahead}), 400, "range_invalid")
    refused(await world.client.get("/reports/trips.csv", params={"to": ahead}), 400, "range_invalid")


async def test_a_report_reaches_back_over_years_and_a_new_fleet_has_no_first_day(world, admin):
    owner, tenant = await fleet(world)
    await premium(admin, tenant)
    world.act_as(member(owner, tenant, "owner"))
    r = await world.client.get("/reports/first-days")
    assert r.status_code == 200, r.text
    assert r.json() == {"trips_from": None, "payments_from": None, "reports_from": None}
    r = await world.client.get("/reports/fleet-days", params={"days": 800})
    assert r.status_code == 200 and len(r.json()["items"]) == 800, r.text
    r = await world.client.get("/reports/vehicle-days", params={"days": 800, "limit": 200})
    assert r.status_code == 200 and r.json() == {"items": [], "after_plate": None}, r.text


async def test_the_export_is_limited_per_user(world, admin):
    owner, tenant = await fleet(world)
    await premium(admin, tenant)
    email = (await world.users.user_get(owner, owner)).email
    assert email is not None
    auth = await sign_in(world, email) | {"X-Rada-Tenant": str(tenant)}
    for _ in range(10):
        r = await world.client.get("/reports/trips.csv", params={"to": str(PAST)}, headers=auth)
        assert r.status_code == 200, r.text
    refused(await world.client.get("/reports/trips.csv", params={"to": str(PAST)}, headers=auth), 429, "rate_limited")
    r = await world.client.get("/reports/fleet-days", headers=auth)
    assert r.status_code == 200, r.text


AT = datetime(2026, 10, 1, 5, tzinfo=UTC)


def trip(n: int, *, money: bool) -> ExportRow:
    return ExportRow(
        uuid4(), PAST, f"KDA {n:03d}A", AT + timedelta(hours=n), None, "=Stage", None, 1500, 600,
        2000 if money else None, None if not money else 1500, 1 if money else None,
    )  # fmt: skip


class Stand:
    """The store's surface, answering from memory: what the routes do with an answer, not what SQL puts in it."""

    def __init__(self, export: list[ExportRow] | Exception):
        self.export = export
        self.calls: list[tuple] = []

    async def fleet_days(self, actor, tenant, to=None, days=1):
        return [FleetDay(PAST, 2, 3, 41500, "mixed", None, None, None, None, 36200)]

    async def vehicle_days(self, actor, tenant, to=None, days=1, after_plate=None, limit=50):
        self.calls.append(("vehicle_days", after_plate, limit))
        rows = [VehicleDay(uuid4(), "KDA 001A", PAST, 3, 41500, "gps", 0, 0, 0, 0)]
        return VehicleDaysPage.of(rows, limit)

    async def export_rows(self, actor, tenant, to, days=1, after=None, limit=500):
        self.calls.append(("export_rows", to, days, after, limit))
        if isinstance(self.export, Exception):
            raise self.export
        start = 0 if after is None else next(i for i, r in enumerate(self.export) if r.trip_id == after.trip_id) + 1
        return ExportPage.of(self.export[start : start + limit], limit)


def stand_in(world, store: Stand) -> None:
    svc = world.app.state.services
    world.app.state.services = dataclasses.replace(svc, reports=store, export=TripsExport(store, page_rows=2))


async def test_figures_pass_through_unchanged_and_null_money_stays_null(world):
    owner, tenant = await fleet(world)
    stand_in(world, store := Stand([]))
    world.act_as(member(owner, tenant, "viewer"))
    r = await world.client.get("/reports/fleet-days")
    assert r.json()["items"] == [
        {
            "day": "2026-10-01", "vehicles": 2, "trips": 3, "km_m": 41500, "km_source": "mixed",
            "expected_cents": None, "taken_cents": None, "cash_cents": None, "cents_per_km": None, "trip_km_m": 36200,
        }
    ]  # fmt: skip
    r = await world.client.get("/reports/vehicle-days", params={"after_plate": "KCZ 999Z", "limit": 1})
    assert r.json()["after_plate"] == "KDA 001A" and r.json()["items"][0]["expected_cents"] == 0
    assert store.calls == [("vehicle_days", "KCZ 999Z", 1)]


async def test_the_csv_streams_every_page_once_with_its_header_first(world):
    owner, tenant = await fleet(world)
    rows = [trip(n, money=n % 2 == 0) for n in range(5)]
    stand_in(world, store := Stand(rows))
    world.act_as(member(owner, tenant, "viewer"))
    r = await world.client.get("/reports/trips.csv", params={"to": str(PAST), "days": 3})
    assert r.status_code == 200, r.text
    lines = r.text.removeprefix(BOM).split("\r\n")
    assert lines[0] + "\r\n" == HEADER and lines[-1] == ""
    body = lines[1:-1]
    assert [line.rsplit(",", 1)[1] for line in body] == [str(t.trip_id) for t in rows]
    assert body[0].split(",")[4] == "'=Stage"
    assert body[0].split(",")[8:11] == ["20.00", "15.00", "1"] and body[1].split(",")[8:11] == ["", "", ""]
    after = [ExportCursor(rows[i].started_at, rows[i].trip_id) for i in (1, 3)]
    assert [c[3] for c in store.calls] == [None, *after]


async def test_a_refused_first_page_is_an_error_answer_not_a_broken_file(world):
    owner, tenant = await fleet(world)
    stand_in(world, Stand(Forbidden(code="feature_off")))
    world.act_as(member(owner, tenant, "owner"))
    r = await world.client.get("/reports/trips.csv", params={"to": str(PAST)})
    refused(r, 403, "feature_off")
    assert r.headers["content-type"].startswith("application/json") and "content-disposition" not in r.headers
