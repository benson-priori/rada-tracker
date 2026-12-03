from dataclasses import dataclass, field
from datetime import datetime, timedelta
from uuid import UUID, uuid4

import pytest

from rada.adapters.geocoder.fake import FakeGeocoder
from rada.adapters.geocoder.port import Place as GeoPlace, cache_key, cell_for
from rada.trips import autozones
from rada.trips.autozones import (
    NAME_MAX,
    RADIUS_M,
    Evidence,
    Known,
    PgAutoZones,
    Source,
    gather,
    plan,
    resolve,
)
from rada.trips.dwell import Place, dwell_places
from rada.trips.passenger_names import ApprovedStage, PassengerNames
from rada.trips.positions import Position
from rada.trips.route_match import Fit
from rada.trips.stages import Catalogue
from tests.contract import RecordingDb
from tests.trips.test_stages import doc, stage
from tests.trips.tracks import BASE, T0, Track, offset

NOW = T0 + timedelta(days=1)
ROUTE = {"id": "r1", "name": "A to D", "stages": ["A", "B", "C", "D"]}
CAT = Catalogue.parse(
    doc(
        stages=[stage("A", 0), stage("B", 3000), stage("C", 6000), stage("D", 9000), stage("Q", 20000)],
        routes=[ROUTE, {"id": "r2", "name": "C to Q", "stages": ["C", "Q"]}],
    ),
    "test",
)
R1, R2 = CAT.routes


def day(east_m: float, still_s: float = 3600, north_m: float = 0, days: int = 1, operating: int = 0) -> Place:
    lat, lon = offset(BASE, east_m=east_m, north_m=north_m)
    return Place(lat, lon, still_s, 0, days, operating)


def service(east_m: float, visits: int = 4, operating: int = 40, hours: float = 3.0) -> Place:
    """A place stood at for hours a visit on few of the vehicle's days: what a garage looks like from outside."""
    return day(east_m, still_s=hours * 3600 * visits, days=visits, operating=operating)


def geocoded(places: dict[Place, GeoPlace]) -> FakeGeocoder:
    g = FakeGeocoder()
    for place, found in places.items():
        g.known[cache_key(place.lat, place.lon)] = found
    return g


def night(east_m: float, still_s: float = 3600, north_m: float = 0) -> Place:
    lat, lon = offset(BASE, east_m=east_m, north_m=north_m)
    return Place(lat, lon, still_s, still_s, 1)


def evidence(*places: Place, fits: tuple[Fit, ...] = (), vehicle: UUID | None = None) -> Evidence:
    return Evidence(vehicle or uuid4(), places, fits, 0)


def cell_key(p: Place) -> str:
    c = cell_for(p.lat, p.lon)
    return f"cell:{c.size}:{c.lat}:{c.lon}"


def test_termini_are_the_places_within_300_m_of_a_leading_route_s_ends():
    e = evidence(day(0, north_m=250), day(3000), day(9000), fits=(Fit(R1, 4, 4),))

    assert e.termini(CAT) == {0, 2}


def test_termini_fall_back_to_every_daytime_place_without_two_at_ends():
    one_end = evidence(day(0), day(3000), fits=(Fit(R1, 4, 4),))
    no_fits = evidence(day(0), day(3000))

    assert one_end.termini(CAT) == {0, 1}
    assert no_fits.termini(CAT) == {0, 1} and no_fits.termini(None) == {0, 1}


def test_a_night_place_is_never_a_terminus_even_at_a_route_s_end():
    at_ends = evidence(day(0), day(9000), night(6000), fits=(Fit(R1, 4, 4), Fit(R2, 2, 2)))
    fallback = evidence(day(3000), night(0), fits=(Fit(R1, 4, 4),))

    assert at_ends.termini(CAT) == {0, 1}
    assert fallback.termini(CAT) == {0} and fallback.termini(None) == {0}


def test_where_one_vehicle_parks_at_night_is_never_main_though_another_ends_trips_there():
    ends_there, parks_there = uuid4(), uuid4()

    p = plan(
        [evidence(day(0, 7200), vehicle=ends_there), evidence(night(100, 3600), vehicle=parks_there)], None, [], NOW
    )

    (zone,) = p.zones
    assert not zone.main and zone.vehicles == 2 and zone.still_s == 10800
    assert p.night[parks_there] == ((night(100).lat, night(100).lon),) and p.night[ends_there] == ()


def test_places_of_different_vehicles_within_300_m_are_one_zone_at_the_longer_one():
    near = plan([evidence(day(0, 600)), evidence(day(250, 900))], None, [], NOW)
    apart = plan([evidence(day(0, 600)), evidence(day(400, 900))], None, [], NOW)

    (zone,) = near.zones
    assert (zone.lat, zone.lon, zone.still_s, zone.vehicles, zone.main) == (day(250).lat, day(250).lon, 1500, 2, True)
    assert [z.still_s for z in apart.zones] == [900, 600]


def test_a_zone_the_owner_removed_is_left_out_and_never_retired():
    named, unnamed = day(0, 900), day(40000, 600)
    known = [Known("stop:test:A", "removed", NOW - timedelta(days=90)), Known(cell_key(unnamed), "removed", NOW)]

    p = plan([evidence(named, unnamed, day(3000, 300))], CAT, known, NOW)

    assert [z.key for z in p.zones] == ["stop:test:B"] and p.retire == ()


def test_only_an_automatic_zone_unseen_for_over_60_days_retires():
    here = day(0)
    known = [
        Known("gone", None, NOW - timedelta(days=61)),
        Known("recent", None, NOW - timedelta(days=59)),
        Known("edited", "edited", NOW - timedelta(days=90)),
        Known("removed", "removed", NOW - timedelta(days=90)),
        Known(cell_key(here), None, NOW - timedelta(days=90)),
    ]

    assert plan([evidence(here)], None, known, NOW).retire == ("gone",)


def test_at_most_200_zones_are_kept_longest_still_first():
    places = [day(1000 * i, still_s=10000 - i) for i in range(201)]

    p = plan([evidence(*places)], None, [], NOW)

    assert len(p.zones) == 200 and p.skipped == 1
    assert min(z.still_s for z in p.zones) == 10000 - 199


def test_stage_names_are_deduped_case_insensitively_and_cut_to_60_with_the_suffix():
    long = "Kencom Stage by the Archives on Moi Avenue opposite the old bus park"
    cat = Catalogue.parse(
        doc(
            stages=[
                stage("K1", 0, name="Kencom"),
                stage("K2", 2000, name="KENCOM"),
                stage("L1", 4000, name=long),
                stage("L2", 6000, name=long),
            ],
            routes=[],
        ),
        "test",
    )

    p = plan([evidence(day(0, 4000), day(2000, 3000), day(4000, 2000), day(6000, 1000))], cat, [], NOW)

    assert [z.name for z in p.zones] == ["Kencom", "KENCOM 2", long[:NAME_MAX].strip(), long[:58].strip() + " 2"]
    assert all(len(z.name) <= NAME_MAX for z in p.zones)
    assert [z.key for z in p.zones] == ["stop:test:K1", "stop:test:K2", "stop:test:L1", "stop:test:L2"]


def test_a_place_with_no_stage_within_150_m_is_keyed_by_its_cell_and_never_named_place_n():
    day_place, night_place, near_stage = day(40000, 900), night(50000, 600), day(140, 300)

    p = plan([evidence(day_place, night_place, near_stage)], CAT, [], NOW)

    keyed = {z.key: z for z in p.zones}
    assert keyed["stop:test:A"].name == "Stage A"
    assert keyed[cell_key(day_place)].name == f"{day_place.lat:.4f}, {day_place.lon:.4f}"
    assert keyed[cell_key(night_place)].name == "Night parking 1"
    for z in p.zones:
        assert z.name and not z.name.startswith("Place ")
    assert len({z.name for z in p.zones}) == 3


def test_night_spots_with_nothing_named_near_are_night_parking_numbered_longest_still_first():
    beside_stage, longer, shorter = night(1000, 900), night(50000, 3600), night(60000, 600)

    p = plan([evidence(day(140, 300), shorter, longer, beside_stage)], CAT, [], NOW)
    keyed = {z.key: z.name for z in p.zones}

    assert keyed[cell_key(beside_stage)] == "Near Stage A"
    assert keyed[cell_key(longer)] == "Night parking 1"
    assert keyed[cell_key(shorter)] == "Night parking 2"


async def test_a_rebuild_keeps_each_night_spots_number_when_the_spots_trade_places_in_still_time():
    first, second = night(50000, 3600), night(60000, 600)
    published = plan([evidence(first, second)], CAT, [], NOW)
    known = [Known(z.key, None, NOW, z.name) for z in published.zones]

    swapped = plan([evidence(night(50000, 600), night(60000, 3600))], CAT, known, NOW)
    resolved = await resolve(swapped, FakeGeocoder())

    for p in (swapped, resolved):
        keyed = {z.key: z.name for z in p.zones}
        assert (keyed[cell_key(first)], keyed[cell_key(second)]) == ("Night parking 1", "Night parking 2")


def test_a_new_night_spot_takes_the_lowest_number_no_zone_still_published_holds():
    old, new = night(50000, 600), night(60000, 3600)
    unseen = Known("cell:250:-1:1", None, NOW - timedelta(days=10), "Night parking 1")
    known = [unseen, Known(cell_key(old), None, NOW, "Night parking 3")]

    keyed = {z.key: z.name for z in plan([evidence(old, new)], CAT, known, NOW).zones}

    assert (keyed[cell_key(old)], keyed[cell_key(new)]) == ("Night parking 3", "Night parking 2")


def test_a_night_number_frees_up_once_its_zone_is_retired_removed_edited_or_named_otherwise():
    beside_stage, new = night(1000, 900), night(60000, 3600)
    known = [
        Known("cell:250:-1:1", None, NOW - timedelta(days=61), "Night parking 1"),
        Known("cell:250:-1:2", "removed", NOW, "Night parking 2"),
        Known("cell:250:-1:3", "edited", NOW, "Night parking 3"),
        Known(cell_key(beside_stage), None, NOW, "Night parking 4"),
    ]

    p = plan([evidence(day(140, 300), beside_stage, new)], CAT, known, NOW)
    keyed = {z.key: z.name for z in p.zones}

    assert (keyed[cell_key(beside_stage)], keyed[cell_key(new)]) == ("Near Stage A", "Night parking 1")
    assert p.retire == ("cell:250:-1:1",)


def test_two_spots_holding_one_number_leave_it_to_the_longer_and_the_other_takes_a_free_one():
    longer, shorter = night(50000, 3600), night(60000, 600)
    known = [
        Known(cell_key(longer), None, NOW, "Night parking 2"),
        Known(cell_key(shorter), None, NOW, "Night parking 2"),
    ]

    keyed = {z.key: z.name for z in plan([evidence(longer, shorter)], CAT, known, NOW).zones}

    assert (keyed[cell_key(longer)], keyed[cell_key(shorter)]) == ("Night parking 2", "Night parking 1")


@pytest.mark.parametrize(
    "name", ["Night parking", "Night parking 0", "Night parking 02", "night parking 2", "Night parking 2 2", "Yard 2"]
)
def test_only_a_name_rada_numbered_itself_is_held_as_a_night_number(name):
    spot = night(50000, 3600)

    (z,) = plan([evidence(spot)], CAT, [Known(cell_key(spot), None, NOW, name)], NOW).zones

    assert z.name == "Night parking 1"


def test_an_unnamed_place_falls_back_to_the_named_one_beside_it_then_to_its_coordinates():
    beside_stage, far_away = day(1000, 900), day(40000, 800)

    p = plan([evidence(beside_stage, far_away, day(140, 300))], CAT, [], NOW)
    keyed = {z.key: z for z in p.zones}

    assert keyed[cell_key(beside_stage)].name == "Near Stage A"
    assert keyed[cell_key(far_away)].name == f"{far_away.lat:.4f}, {far_away.lon:.4f}"


def test_the_kind_of_every_zone_comes_from_the_fleet_s_own_standing_before_a_provider_is_asked():
    places = (day(0), day(3000), day(9000), night(50000))
    p = plan([evidence(*places, fits=(Fit(R1, 4, 4),))], CAT, [], NOW)
    kinds = {z.key: z.kind for z in p.zones}

    assert kinds["stop:test:A"] == "terminus" and kinds["stop:test:D"] == "terminus"
    assert kinds["stop:test:B"] == "stage", "a stage on the way is not a place a trip turns round at"
    assert kinds[cell_key(night(50000))] == "night"
    assert sum(z.main for z in p.zones) == 2


async def test_the_geocoder_names_a_place_the_catalogue_does_not_know():
    unknown = day(40000, 900)
    g = geocoded({unknown: GeoPlace("Globe Roundabout", "poi", "fake")})

    p = await resolve(plan([evidence(unknown, day(140, 300))], CAT, [], NOW), g)

    assert {z.key: z.name for z in p.zones}[cell_key(unknown)] == "Globe Roundabout"


async def test_the_name_passengers_use_wins_over_the_catalogue_and_the_geocoder():
    on_stop, unknown, elsewhere = day(0, 4000), day(40000, 900), day(9000, 300)
    names = PassengerNames(
        (
            ApprovedStage("Konja", *offset(BASE, east_m=40), 100),
            ApprovedStage("Archives", *offset(BASE, east_m=40020), 150),
            ApprovedStage("Too far", *offset(BASE, east_m=9500), 100),
        )
    )
    g = geocoded({unknown: GeoPlace("Globe Roundabout", "poi", "fake")})

    p = await resolve(plan([evidence(on_stop, unknown, elsewhere)], CAT, [], NOW, names), g)

    named = {z.key: z.name for z in p.zones}
    assert named["stop:test:A"] == "Konja"
    assert named[cell_key(unknown)] == "Archives"
    assert named["stop:test:D"] == "Stage D"
    assert {z.key: z.stage for z in p.zones}["stop:test:A"] == "Stage A"


def test_a_place_inside_two_approved_stages_takes_the_nearer_centre_s_name():
    names = PassengerNames(
        (
            ApprovedStage("Kencom", *offset(BASE, east_m=0), 500),
            ApprovedStage("Ambassadeur", *offset(BASE, east_m=120), 100),
        )
    )

    assert names.covering(*offset(BASE, east_m=100)) == "Ambassadeur"
    assert names.covering(*offset(BASE, east_m=-300)) == "Kencom"
    assert names.covering(*offset(BASE, east_m=900)) == ""
    assert PassengerNames().covering(*BASE) == ""


async def test_a_petrol_station_car_wash_or_garage_is_a_zone_of_that_kind_and_never_a_terminus():
    fuel, wash, garage = day(10000, 900), day(20000, 800), day(30000, 700)
    g = geocoded(
        {
            fuel: GeoPlace("Shell Westlands", "fuel", "fake"),
            wash: GeoPlace("Sparkle Car Wash", "car_wash", "fake"),
            garage: GeoPlace("Toyota Kenya Service", "garage", "fake"),
        }
    )

    p = await resolve(plan([evidence(fuel, wash, garage)], None, [], NOW), g)
    by_key = {z.key: z for z in p.zones}

    assert by_key[cell_key(fuel)].kind == "fuel" and by_key[cell_key(fuel)].name == "Shell Westlands"
    assert by_key[cell_key(wash)].kind == "car_wash"
    assert by_key[cell_key(garage)].kind == "garage"
    assert not any(z.main for z in p.zones) and all(z.noise for z in p.zones)


async def test_long_seldom_daytime_stands_with_no_landmark_are_a_garage():
    workshop, stage_all_day = service(10000), day(20000, 3600 * 8, days=38, operating=40)
    g = geocoded({workshop: GeoPlace("Enterprise Road", "road", "fake")})

    p = await resolve(plan([evidence(workshop, stage_all_day)], None, [], NOW), g)
    by_key = {z.key: z for z in p.zones}

    assert by_key[cell_key(workshop)].kind == "garage" and by_key[cell_key(workshop)].name == "Enterprise Road"
    assert by_key[cell_key(stage_all_day)].kind == "terminus"


async def test_a_night_spot_and_a_catalogue_stop_are_never_sent_to_the_provider_and_keep_their_kind():
    spot = night(40000, 900)
    g = geocoded({spot: GeoPlace("Shell Westlands", "fuel", "fake")})

    p = await resolve(plan([evidence(spot, service(140))], CAT, [], NOW), g)
    by_key = {z.key: z for z in p.zones}

    assert by_key[cell_key(spot)].kind == "night" and by_key[cell_key(spot)].name != "Shell Westlands"
    assert by_key["stop:test:A"].kind == "terminus" and by_key["stop:test:A"].name == "Stage A"
    assert g.calls == []


async def test_a_place_where_any_vehicle_parks_at_night_is_a_night_spot_and_stays_private():
    parks, ends = uuid4(), uuid4()
    spot = night(40100, 3600)
    g = geocoded({spot: GeoPlace("Someone's Road", "road", "fake")})

    p = await resolve(plan([evidence(day(40000, 7200), vehicle=ends), evidence(spot, vehicle=parks)], None, [], NOW), g)

    assert [z.kind for z in p.zones] == ["night"] and g.calls == []


async def test_a_provider_that_fails_costs_one_lookup_and_the_plan_still_names_every_zone():
    g = geocoded({})
    g.fail_next("temporary", times=5)
    drafted = plan([evidence(day(10000, 900), day(20000, 800))], None, [], NOW)

    p = await resolve(drafted, g)

    assert len(g.calls) == 0
    assert [z.kind for z in p.zones] == [z.kind for z in drafted.zones]
    assert all(z.name for z in p.zones)


async def test_no_provider_leaves_the_plan_exactly_as_the_fleet_s_evidence_made_it():
    drafted = plan([evidence(day(10000, 900), day(140, 300))], CAT, [], NOW)

    assert await resolve(drafted, None) == drafted


async def test_the_published_payload_carries_the_kind_beside_main():
    fuel = day(10000, 900)
    p = await resolve(
        plan([evidence(fuel, day(140, 300))], CAT, [], NOW), geocoded({fuel: GeoPlace("Shell", "fuel", "fake")})
    )
    zones, _, _ = p.payload()

    by_key = {z["key"]: z for z in zones}
    assert by_key[cell_key(fuel)]["kind"] == "fuel" and by_key[cell_key(fuel)]["main"] is False
    assert by_key["stop:test:A"]["kind"] == "terminus" and by_key["stop:test:A"]["main"] is True


def test_the_payload_lists_every_vehicle_s_night_spots_and_zones_at_150_m():
    parks, never_parks = uuid4(), uuid4()
    six_nights = [night(2000 * i, still_s=1000 - i) for i in range(6)]

    p = plan([evidence(*six_nights, vehicle=parks), evidence(day(40000), vehicle=never_parks)], None, [], NOW)
    zones, retire, nights = p.payload()

    assert {z["radius_m"] for z in zones} == {RADIUS_M} == {150} and retire == []
    by_vehicle = {n["vehicle_id"]: n["spots"] for n in nights}
    assert by_vehicle[str(never_parks)] == []
    assert len(by_vehicle[str(parks)]) == 5 and {s["radius_m"] for s in by_vehicle[str(parks)]} == {150}


@dataclass
class FakeSide:
    links: list[Source]
    by_imei: dict[str, list[Position]]
    calls: list[tuple[str, datetime, int]] = field(default_factory=list)

    async def sources(self, tenant: UUID) -> list[Source]:
        return self.links

    async def positions(self, imei: str, after: datetime, limit: int) -> list[Position]:
        self.calls.append((imei, after, limit))
        return [p for p in self.by_imei.get(imei, []) if p.time > after][:limit]


async def test_gather_reads_page_by_page_from_the_last_row_s_time(monkeypatch):
    monkeypatch.setattr(autozones, "PAGE", 7)
    vehicle = uuid4()
    ps = Track(at=T0).dwell(300).drive(east_m=3000).dwell(200).positions
    side = FakeSide([Source(vehicle, "111", T0, None)], {"111": ps})
    seen: list[tuple[UUID, int]] = []

    (e,) = await gather(side, uuid4(), None, NOW, progress=lambda v, n: seen.append((v, n)))

    assert e.positions == len(ps) and seen == [(vehicle, len(ps))]
    assert [after for _, after, _ in side.calls[1:]] == [ps[i].time for i in range(6, len(ps), 7)]
    assert e.places == tuple(dwell_places(ps, radius_m=RADIUS_M)) and e.fits == ()


async def test_a_tracker_s_positions_after_it_moved_off_a_vehicle_count_for_the_next_one(monkeypatch):
    monkeypatch.setattr(autozones, "PAGE", 10)
    first, second = uuid4(), uuid4()
    ps = Track(at=T0).dwell(600).drive(east_m=3000).dwell(600).positions
    moved = ps[150].time
    side = FakeSide([Source(first, "111", T0, moved), Source(second, "111", moved, None)], {"111": ps})

    a, b = await gather(side, uuid4(), None, NOW)

    assert (a.vehicle, a.positions, b.vehicle, b.positions) == (first, 150, second, len(ps) - 150)
    afters = [after for _, after, _ in side.calls]
    assert afters[15:17] == [ps[149].time, moved - timedelta(microseconds=1)]


async def test_gather_reads_no_further_back_than_the_lookback():
    vehicle = uuid4()
    old = Track(at=NOW - timedelta(days=70)).dwell(600).positions
    recent = Track(at=NOW - timedelta(days=2)).dwell(600).positions
    side = FakeSide([Source(vehicle, "111", NOW - timedelta(days=100), None)], {"111": old + recent})

    (e,) = await gather(side, uuid4(), None, NOW)

    assert side.calls[0][1] == NOW - timedelta(days=60, microseconds=1)
    assert e.positions == len(recent)


async def test_two_links_of_one_vehicle_are_read_in_order_and_each_span_ends_cleanly():
    vehicle = uuid4()
    earlier = Track(at=T0).dwell(600).positions
    later = Track(at=T0 + timedelta(hours=2)).dwell(600).positions
    side = FakeSide(
        [
            Source(vehicle, "222", T0 + timedelta(hours=1), None),
            Source(vehicle, "111", T0 - timedelta(hours=1), T0 + timedelta(hours=1)),
        ],
        {"111": earlier, "222": later},
    )

    (e,) = await gather(side, uuid4(), None, NOW)

    assert [imei for imei, _, _ in side.calls] == ["111", "222"]
    assert e.positions == len(earlier) + len(later)
    (place,) = e.places
    assert place.still_s == 2 * (len(earlier) - 1) * 5


async def test_gather_fits_the_routes_driven_and_their_ends_are_the_termini():
    cat = Catalogue.parse(
        doc(
            stages=[stage(sid, 1000 * i) for i, sid in enumerate("ABCDEF")],
            routes=[
                {"id": "out", "name": "A to F", "stages": list("ABCDEF")},
                {"id": "back", "name": "F to A", "stages": list("FEDCBA")},
            ],
        ),
        "test",
    )
    vehicle = uuid4()
    t = Track(at=T0, step_s=1).dwell(900).drive(east_m=2000).dwell(300).drive(east_m=3000).dwell(900)
    side = FakeSide([Source(vehicle, "111", T0, None)], {"111": t.positions})

    (e,) = await gather(side, uuid4(), cat, NOW)

    assert [f.route.id for f in e.fits] == ["out"]
    stops = [cat.nearest(p.lat, p.lon, 150).id for p in e.places]
    assert sorted(stops) == ["A", "C", "F"]
    assert {stops[i] for i in e.termini(cat)} == {"A", "F"}


async def test_every_automatic_zone_call_is_on_the_workers_contract():
    db = RecordingDb("rada_worker", {"fleet.stage_catalogues_list": [{"key": "test", "active": True}]})
    side = PgAutoZones(db)

    await side.sources(uuid4())
    await side.positions("354000000000001", T0, 10)
    await side.catalogue()
    await side.passenger_names()
    await side.known(uuid4())
    await side.publish(uuid4(), plan([evidence(day(0))], None, [], NOW))

    assert [fn for fn, _ in db.calls] == [
        "fleet.auto_zone_sources",
        "telemetry.positions_since",
        "fleet.stage_catalogues_list",
        "fleet.stage_stops_list",
        "fleet.stage_routes_list",
        "fleet.named_stages_active",
        "fleet.auto_zones_list",
        "fleet.zone_set_auto_publish",
    ]
