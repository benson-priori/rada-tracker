"""A trip its origin's own routes would call off route is judged by a route of the origin's town instead: one learned
from the stage the vehicle stood in too briefly to start there, or one that ends at another stage of the town it came
into. The towns copy the shape of Nairobi's Kencom and Odeon, 150 m circles 120 m apart edge to edge, on 2026-11-30 to
12-02. Every track here is synthetic."""

import json

from rada.trips.outings import GROUP_GAP_M
from rada.trips.routes import Checkpoint, Route
from rada.trips.zones import Zone, ZoneKind, ZoneSet
from tests.trips.scenarios.cbd import through, v3
from tests.trips.tracks import BASE, Track, offset

HOME, NEAR, MIDDLE, OUT, OUTER = "Home Terminus", "Near Stage", "Middle Stage", "Out Terminus", "Outer Terminus"
RADIUS = 150
NEAR_E, MIDDLE_E, OUT_E, OUTER_E = 9700, 10120, 20000, 20420
"""Each circle's centre, metres east of home: two towns of two circles 120 m apart edge to edge."""
ON_THE_ROAD_E = (13000, 16000, 19000)
PROPOSAL = {
    "arrive_min_stay_s": 60,
    "stage_min_stay_s": 300,
    "stage_hop_m": 3000,
    "arrive_stay_m": 50,
    "park_radius_m": 4000,
    "edge_m": 150,
}
"""Rules proposal 3."""


def route(route_id: str, origin: str, destination: str, *east_m: float) -> Route:
    return Route(route_id, origin, destination, tuple(Checkpoint(*offset(BASE, east_m=e)) for e in east_m), 0.9)


HOMEWARD = route("homeward", NEAR, HOME, 6000, 3000)
"""The near stage's own route, which never ends in the eastern town."""


def towns(*routes: Route) -> ZoneSet:
    def at(name: str, east_m: float, kind: str = "") -> Zone:
        lat, lon = offset(BASE, east_m=east_m)
        return Zone(name, lat, lon, RADIUS, True, kind)

    zones = (
        at(HOME, 0),
        at(NEAR, NEAR_E, ZoneKind.STAGE),
        at(MIDDLE, MIDDLE_E, ZoneKind.STAGE),
        at(OUT, OUT_E),
        at(OUTER, OUTER_E),
    )
    return ZoneSet(1, zones, routes)


def proposal(**changed: float) -> object:
    return v3(**(PROPOSAL | {"group_gap_m": GROUP_GAP_M} | changed))


def verdict(trip: dict) -> tuple:
    return (
        trip["start_zone"],
        trip["end_zone"],
        trip["reason"],
        trip.get("checkpoints_passed"),
        trip.get("checkpoints_total"),
    )


def from_near() -> Track:
    return Track(here=offset(BASE, east_m=NEAR_E)).dwell(600)


def straight_out() -> Track:
    """Loaded at the middle stage, the town's last on the road east, then straight out to the eastern town."""
    return Track(here=offset(BASE, east_m=MIDDLE_E)).dwell(600).drive(east_m=OUT_E - MIDDLE_E, kmh=50).dwell(600)


def short_at_middle() -> Track:
    """Loaded at the near stage, stood four minutes at the middle one, short of its five, then out east."""
    track = from_near().drive(east_m=MIDDLE_E - NEAR_E, kmh=20).dwell(240)
    return track.drive(east_m=OUT_E - MIDDLE_E, kmh=50).dwell(600)


def test_a_run_that_stood_short_at_a_stage_of_its_town_is_judged_by_that_stages_route():
    zones = towns(HOMEWARD, route("from middle", MIDDLE, OUT, *ON_THE_ROAD_E))
    [trip] = through(proposal(), short_at_middle().positions, zones).trips
    assert verdict(trip) == (NEAR, OUT, "arrived", 3, 3)
    assert trip["status"] != "short"


def test_a_run_into_another_stage_of_its_routes_end_town_is_judged_by_that_route():
    zones = towns(HOMEWARD, route("to outer", MIDDLE, OUTER, *ON_THE_ROAD_E))
    [trip] = through(proposal(), straight_out().positions, zones).trips
    assert verdict(trip) == (MIDDLE, OUT, "arrived", 3, 3)


def test_without_towns_both_runs_are_off_route_as_before():
    cases = (
        (short_at_middle(), route("from middle", MIDDLE, OUT, *ON_THE_ROAD_E), NEAR),
        (straight_out(), route("to outer", MIDDLE, OUTER, *ON_THE_ROAD_E), MIDDLE),
    )
    for track, other, origin in cases:
        [trip] = through(proposal(group_gap_m=0), track.positions, towns(HOMEWARD, other)).trips
        assert verdict(trip) == (origin, OUT, "off_route_end", None, None)


def test_an_origin_without_routes_of_its_own_stays_unjudged():
    zones = towns(route("from middle", MIDDLE, OUT, *ON_THE_ROAD_E))
    [trip] = through(proposal(), short_at_middle().positions, zones).trips
    assert verdict(trip) == (NEAR, OUT, "arrived", None, None)
    assert trip["reasons"] == []


def test_a_run_back_into_its_own_town_is_never_rescued_by_a_route_inside_the_town():
    """Kencom's van back at Odeon is off route even though a route runs from Odeon to Kencom's town."""
    north = tuple(Checkpoint(*offset(BASE, east_m=NEAR_E, north_m=n)) for n in (2000, 3000))
    zones = towns(HOMEWARD, Route("across town", MIDDLE, NEAR, north, 0.9))
    track = from_near().drive(north_m=5000, kmh=50).drive(east_m=MIDDLE_E - NEAR_E, kmh=50)
    track.drive(north_m=-5000, kmh=50).dwell(600)
    [trip] = through(proposal(), track.positions, zones).trips
    assert verdict(trip) == (NEAR, MIDDLE, "off_route_end", None, None)


def test_a_state_saved_mid_run_judges_the_run_as_one_pass_does():
    zones = towns(HOMEWARD, route("from middle", MIDDLE, OUT, *ON_THE_ROAD_E))
    track = from_near().drive(east_m=MIDDLE_E - NEAR_E, kmh=20).dwell(240).drive(east_m=4500, kmh=50)
    cut_at = len(track.positions)
    track.drive(east_m=OUT_E - MIDDLE_E - 4500, kmh=50).dwell(600)
    engine = proposal()
    first = engine.run(None, track.positions[:cut_at], zones)
    second = engine.run(json.loads(json.dumps(first.state)), track.positions[cut_at:], zones)
    closed, _ = engine.cut(second.state)
    trips = [t for t in first.trips + second.trips if t["status"] != "live"] + closed
    assert trips == through(engine, track.positions, zones).trips
    assert verdict(trips[0]) == (NEAR, OUT, "arrived", 3, 3)


THE_LONG_WAY = Route(
    "the long way",
    MIDDLE,
    OUT,
    tuple(
        Checkpoint(*offset(BASE, east_m=e, north_m=n))
        for e, n in ((13000, 0), (13000, 20000), (19000, 20000), (19000, 0))
    ),
    0.9,
)
"""A route of the town learned from a run far north and back: its checkpoints span over four times the line between
its ends."""


def test_a_town_route_that_winds_names_the_arrival_but_does_not_judge_it():
    zones = towns(HOMEWARD, THE_LONG_WAY)
    [trip] = through(proposal(route_span_ratio=3), short_at_middle().positions, zones).trips
    assert verdict(trip) == (NEAR, OUT, "arrived", None, None)
    assert (trip["status"], trip["reasons"]) == ("done", [])


def test_without_the_span_ratio_the_winding_town_route_judges_the_run_short():
    zones = towns(HOMEWARD, THE_LONG_WAY)
    [trip] = through(proposal(), short_at_middle().positions, zones).trips
    assert (trip["reason"], trip["status"], trip["checkpoints_total"]) == ("arrived", "short", 4)
