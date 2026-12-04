"""Rules proposal 3: a departure that is not yet a trip asks a stage's stay before it is at the stage. On a busy road
the stages stand a few hundred metres apart, so a matatu leaving one passes the next before it has gone far enough to
be a trip. Driving through keeps the trip's start where the vehicle left; staying makes the short run a positioning
run and the trip starts at the stage it stayed in. Every track here is synthetic."""

from rada.trips.events import CloseReason, NoiseKind
from rada.trips.zones import Zone, ZoneKind, ZoneSet
from tests.trips.scenarios.cbd import Outcome, through, v3
from tests.trips.tracks import ALPHA, Track, offset

ORIGIN, FIRST, SECOND, THIRD, TOWN = "Origin Stage", "First Stop", "Second Stop", "Third Stop", "Town Terminus"
CONFIG = {
    "zone_debounce_pings": 2,
    "first_checkpoint_window_s": 600,
    "confirm_travel_m": 1000,
    "arrive_min_stay_s": 60,
    "arrive_stay_m": 50,
    "stage_min_stay_s": 300,
    "stage_hop_m": 3000,
}
NO_STAY = CONFIG | {"arrive_min_stay_s": 0, "stage_min_stay_s": 0}


def zone(name: str, north_m: float, kind: ZoneKind) -> Zone:
    lat, lon = offset(ALPHA, north_m=north_m)
    return Zone(name, lat, lon, 80, True, kind.value)


ZONES = ZoneSet(
    1,
    (
        zone(ORIGIN, 0, ZoneKind.STAGE),
        zone(FIRST, 920, ZoneKind.STAGE),
        zone(SECOND, 1220, ZoneKind.STAGE),
        zone(THIRD, 1405, ZoneKind.STAGE),
        zone(TOWN, 12000, ZoneKind.TERMINUS),
    ),
)


def replay(track: Track, config: dict[str, float] = CONFIG, zones: ZoneSet = ZONES) -> Outcome:
    return through(v3(**config), track.positions, zones)


def legs(outcome: Outcome) -> list[tuple[str | None, str | None, str]]:
    return [(t["start_zone"], t["end_zone"], t["reason"]) for t in outcome.trips]


def noise(outcome: Outcome) -> list[tuple[str, str]]:
    return [(n["zone"], n["kind"]) for n in outcome.noise]


def from_origin() -> Track:
    return Track(here=ALPHA).dwell(60)


def stop_and_go() -> Track:
    """Loads briefly at each stop up the road, standing four minutes at the last, then runs to town."""
    track = from_origin().drive(north_m=920).dwell(30).drive(north_m=300).dwell(20).drive(north_m=185).dwell(240)
    return track.drive(north_m=10595).dwell(400)


def test_a_departure_through_the_stops_up_the_road_keeps_its_start():
    outcome = replay(stop_and_go())
    assert legs(outcome) == [(ORIGIN, TOWN, CloseReason.ARRIVED.value)]
    assert noise(outcome) == []
    assert {FIRST, SECOND, THIRD} <= set(outcome.trips[0]["via"])


def test_with_no_stay_each_stop_ends_the_departure_as_before():
    outcome = replay(stop_and_go(), NO_STAY)
    assert legs(outcome) == [(THIRD, TOWN, CloseReason.ARRIVED.value)]
    assert noise(outcome)[0] == (ORIGIN, NoiseKind.LOOP.value)
    assert {kind for _, kind in noise(outcome)} == {NoiseKind.LOOP.value}


def test_staying_at_the_next_stop_is_a_positioning_run_and_the_trip_starts_there():
    outcome = replay(from_origin().drive(north_m=920).dwell(360).drive(north_m=11080).dwell(400))
    assert legs(outcome) == [(FIRST, TOWN, CloseReason.ARRIVED.value)]
    assert noise(outcome) == [(ORIGIN, NoiseKind.POSITIONING.value)]


def test_coming_back_from_the_next_stop_is_one_loop_from_the_origin():
    outcome = replay(from_origin().drive(north_m=920).dwell(30).drive(north_m=-920).dwell(400))
    assert legs(outcome) == []
    assert noise(outcome) == [(ORIGIN, NoiseKind.LOOP.value)]


def test_creeping_in_a_stop_past_the_first_checkpoint_window_leaves_from_that_stop():
    """Two stands 80 m apart in the stop never make a stay, and the window ends while it creeps: the departure would
    end as nothing, so the vehicle moved to the stop and its trip starts there."""
    track = from_origin().drive(north_m=880).dwell(280).drive(north_m=80).dwell(280)
    outcome = replay(track.drive(north_m=11040).dwell(400))
    assert legs(outcome) == [(FIRST, TOWN, CloseReason.ARRIVED.value)]
    assert noise(outcome) == [(ORIGIN, NoiseKind.POSITIONING.value)]


def test_a_departure_saved_while_it_waits_in_a_stop_resumes_the_same():
    track = from_origin().drive(north_m=920)
    split = len(track.positions) + 20
    track.dwell(360).drive(north_m=11080).dwell(400)
    engine = v3(**CONFIG)
    first = engine.run(None, track.positions[:split], ZONES)
    assert first.state["state"] == "candidate" and first.state["pending"]["zone"]["name"] == FIRST
    second = engine.run(first.state, track.positions[split:], ZONES)
    closed, still_out = engine.cut(second.state)
    trips = [t for t in first.trips + second.trips if t["status"] != "live"] + closed
    assert [(t["start_zone"], t["end_zone"]) for t in trips] == [(FIRST, TOWN)]
    assert [n["kind"] for n in first.excursions + second.excursions + still_out] == [NoiseKind.POSITIONING.value]


CITY = "City Terminus"
CITY_ZONES = ZoneSet(
    1,
    (
        zone(CITY, 0, ZoneKind.TERMINUS),
        zone(FIRST, 400, ZoneKind.STAGE),
        zone(SECOND, 700, ZoneKind.STAGE),
        zone(TOWN, 12000, ZoneKind.TERMINUS),
    ),
)


def test_driving_through_a_stop_does_not_make_a_short_hop_out_of_a_terminus_a_trip():
    """In town a terminus and two stages stand a few hundred metres apart, with no routes learned from the terminus.
    The hop drives through the first stage and stays at the second, 700 m out: short of the distance a trip needs."""
    track = Track(here=ALPHA).dwell(60).drive(north_m=700).dwell(360).drive(north_m=11300).dwell(400)
    outcome = replay(track, zones=CITY_ZONES)
    assert legs(outcome) == [(SECOND, TOWN, CloseReason.ARRIVED.value)]
    assert noise(outcome) == [(CITY, NoiseKind.POSITIONING.value)]


def test_a_run_through_the_stops_out_of_a_terminus_is_a_trip_once_it_has_gone_far_enough():
    outcome = replay(Track(here=ALPHA).dwell(60).drive(north_m=12000).dwell(400), zones=CITY_ZONES)
    assert legs(outcome) == [(CITY, TOWN, CloseReason.ARRIVED.value)]
    assert noise(outcome) == []
    assert {FIRST, SECOND} <= set(outcome.trips[0]["via"])


NEAR = "Near Stop"
NEAR_ZONES = ZoneSet(
    1, (zone(ORIGIN, 0, ZoneKind.STAGE), zone(NEAR, 300, ZoneKind.STAGE), zone(TOWN, 12000, ZoneKind.TERMINUS))
)


def through_a_jam() -> Track:
    """Creeps through the stop 300 m on for over five minutes without standing still long enough to stay, then crawls
    on: it has gone 1 km only after ten minutes from the origin, but within ten minutes of leaving the stop."""
    track = from_origin().drive(north_m=300).dwell(150).drive(north_m=60, kmh=5).dwell(150)
    return track.drive(north_m=700, kmh=5).drive(north_m=10940).dwell(400)


def test_a_departure_creeping_through_the_next_stop_has_its_window_from_leaving_it():
    outcome = replay(through_a_jam(), zones=NEAR_ZONES)
    assert legs(outcome) == [(ORIGIN, TOWN, CloseReason.ARRIVED.value)]
    assert noise(outcome) == []
    assert NEAR in outcome.trips[0]["via"]


def test_a_departure_saved_after_driving_through_a_stop_resumes_the_same():
    track = through_a_jam()
    engine = v3(**CONFIG)
    split = next(i for i, p in enumerate(track.positions) if p.lat >= offset(ALPHA, north_m=500)[0])
    first = engine.run(None, track.positions[:split], NEAR_ZONES)
    assert first.state["state"] == "candidate" and "through_at" in first.state
    second = engine.run(first.state, track.positions[split:], NEAR_ZONES)
    closed, still_out = engine.cut(second.state)
    trips = [t for t in first.trips + second.trips if t["status"] != "live"] + closed
    assert [(t["start_zone"], t["end_zone"]) for t in trips] == [(ORIGIN, TOWN)]
    assert first.excursions + second.excursions + still_out == []
