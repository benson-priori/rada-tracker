"""The owner app's home reads through `create_app`: the day summary and the map layers. Against the published
procedures: a fresh fleet's empty day and empty layers, and each gate, a vehicle of another fleet or none at all
answering 404 as if it did not exist. The figures are the procedures' and `summarise`'s, tested in SQL and in
tests/reports; stand-in stores show the routes shape them as the contract says, money hidden included."""

import dataclasses
from datetime import UTC, date, datetime
from uuid import uuid4

from rada.core.opday import operating_day
from rada.fleet.models import Zone, ZoneRoute, ZoneSet
from rada.identity.actor import Actor
from rada.reports.day_summary import VehicleDayRow, summarise
from tests.api.test_fleet_routes import added
from tests.api.world import fleet, member, refused, staff, staff_user

SUMMARY = "/reports/day-summary"
LAYERS = "/live/layers"
PAST = date(2026, 10, 1)


def today() -> date:
    return operating_day(datetime.now(UTC))


async def test_a_fresh_fleet_reads_an_empty_day_and_no_layers(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))

    r = await world.client.get(SUMMARY)
    assert r.status_code == 200, r.text
    assert r.json() == {
        "day": str(today()),
        "fleet": {
            "trips_done": 0,
            "trip_distance_m": 0,
            "average_trip_s": None,
            "km_m": 0,
            "mpesa": {"state": "not_linked"},
        },
        "vehicles": [],
    }
    r = await world.client.get(LAYERS)
    assert r.status_code == 200 and r.json() == {"zone_set_version": None, "zones": [], "routes": []}, r.text


async def test_one_vehicle_reads_its_own_day(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    mine = await added(world)

    r = await world.client.get(SUMMARY, params={"vehicle_id": mine["id"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert [(v["vehicle_id"], v["plate"], v["trips_done"]) for v in body["vehicles"]] == [
        (mine["id"], mine["plate"], 0)
    ]
    assert body["fleet"]["trips_done"] == 0


async def test_home_routes_reach_only_the_actors_own_fleet(world):
    owner_a, a = await fleet(world)
    owner_b, b = await fleet(world)
    world.act_as(member(owner_b, b, "owner"))
    theirs = (await added(world))["id"]

    world.act_as(member(owner_a, a, "owner"))
    refused(await world.client.get(SUMMARY, params={"vehicle_id": theirs}), 404, "vehicle_not_found")
    refused(await world.client.get(SUMMARY, params={"vehicle_id": str(uuid4())}), 404, "vehicle_not_found")
    assert (await world.client.get(SUMMARY)).json()["vehicles"] == []

    world.act_as(member(owner_a, b, "owner"))
    refused(await world.client.get(SUMMARY), 403, "not_a_member")
    refused(await world.client.get(LAYERS), 403, "not_a_member")
    world.act_as(staff(await staff_user(world, "support"), "support"))
    refused(await world.client.get(SUMMARY), 403, "permission_denied")
    refused(await world.client.get(LAYERS), 403, "permission_denied")
    world.act_as(Actor(user_id=owner_a, kind="owner_user", session_id=uuid4()))
    refused(await world.client.get(SUMMARY), 403, "permission_denied")
    refused(await world.client.get(LAYERS), 403, "permission_denied")


class Reports:
    def __init__(self, rows: list[VehicleDayRow]):
        self.rows = rows
        self.days: list[date] = []

    async def day_summary(self, actor, tenant, day, vehicle=None):
        self.days.append(day)
        return summarise(self.rows)


async def test_the_day_is_shaped_as_the_contract_says_and_hidden_money_stays_hidden(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    v = uuid4()
    svc = world.app.state.services
    store = Reports([VehicleDayRow(v, "KDA 001A", 3, 41500, 5400, 47200, True, 90000)])
    world.app.state.services = dataclasses.replace(svc, reports=store)

    r = await world.client.get(SUMMARY, params={"day": str(PAST)})
    assert r.status_code == 200, r.text
    figures = {"trips_done": 3, "trip_distance_m": 41500, "average_trip_s": 1800, "km_m": 47200}
    received = {"state": "received", "received_cents": 90000, "per_trip_cents": 30000}
    assert r.json() == {
        "day": str(PAST),
        "fleet": {**figures, "mpesa": received},
        "vehicles": [{"vehicle_id": str(v), "plate": "KDA 001A", **figures, "mpesa": received}],
    }
    store.rows = [VehicleDayRow(v, "KDA 001A", 3, 41500, 5400, 47200, None, None)]
    body = (await world.client.get(SUMMARY)).json()
    assert body["fleet"]["mpesa"] == {"state": "hidden"} == body["vehicles"][0]["mpesa"]
    assert store.days == [PAST, today()]


class Fleet:
    def __init__(self):
        self.set = ZoneSet(uuid4(), uuid4(), 4, "published", 2, datetime.now(UTC), datetime.now(UTC))
        self.origin = Zone(uuid4(), self.set.id, "Mirema", -1.2155, 36.8902, 150, True, [])
        self.end = Zone(uuid4(), self.set.id, "Kencom", -1.2853, 36.8253, 120, True, [])
        self.read: list[object] = []

    async def zone_set_current(self, actor, tenant, include_draft=False):
        return self.set

    async def zones_list(self, actor, tenant, zone_set=None):
        self.read.append(zone_set)
        return [self.origin, self.end]

    async def zone_routes_list(self, actor, tenant, zone_set=None):
        self.read.append(zone_set)
        return [ZoneRoute(uuid4(), self.origin.id, self.end.id, [{"lat": -1.2501, "lon": 36.8602}])]


async def test_layers_read_one_set_and_name_the_route_ends(world):
    owner, tenant = await fleet(world)
    world.act_as(member(owner, tenant, "owner"))
    store = Fleet()
    world.app.state.services = dataclasses.replace(world.app.state.services, fleet=store)

    r = await world.client.get(LAYERS)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["zone_set_version"] == 4
    assert [(z["name"], z["main"]) for z in body["zones"]] == [("Mirema", True), ("Kencom", True)]
    [route] = body["routes"]
    assert (route["origin_zone_id"], route["destination_zone_id"]) == (str(store.origin.id), str(store.end.id))
    assert route["checkpoints"] == [{"lat": -1.2501, "lon": 36.8602}]
    assert store.read == [store.set.id, store.set.id]
