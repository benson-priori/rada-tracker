"""Rules proposal 3: whether a departure is a trip does not hang on one learned point. A route's first checkpoint
confirms a departure early, but one that misses it, because the nightly re-learn moved it off the road the run took,
is still a trip once it has gone farther than a yard move goes, or once it stays in another terminus after travelling
as far as a trip must; the routes from its origin then judge how it went. Every track here is synthetic."""

import pytest

from rada.trips.events import CloseReason, NoiseKind
from rada.trips.routes import Checkpoint, Route
from rada.trips.zones import Zone, ZoneKind, ZoneSet
from tests.trips.scenarios.cbd import Outcome, through, v3
from tests.trips.tracks import ALPHA, Track, offset

ORIGIN, STAGE, TOWN = "Origin Stage", "Far Stage", "Town Terminus"
CONFIG = {
    "zone_debounce_pings": 2,
    "first_checkpoint_window_s": 600,
    "confirm_travel_m": 1000,
    "arrive_min_stay_s": 60,
    "arrive_stay_m": 50,
    "stage_min_stay_s": 300,
    "stage_hop_m": 3000,
    "park_radius_m": 4000,
}
NO_PARK = CONFIG | {"park_radius_m": 0}
NO_STAY = CONFIG | {"arrive_min_stay_s": 0, "stage_min_stay_s": 0}
ON_ROAD, MOVED_OFF = 0.0, 350.0


def zone(name: str, north_m: float, kind: ZoneKind) -> Zone:
    lat, lon = offset(ALPHA, north_m=north_m)
    return Zone(name, lat, lon, 80, True, kind.value)


def checkpoint(north_m: float, east_m: float = 0.0) -> Checkpoint:
    return Checkpoint(*offset(ALPHA, east_m=east_m, north_m=north_m))


def zone_set(first_east_m: float) -> ZoneSet:
    """One route from the origin to town, its first checkpoint `first_east_m` off the road every track drives."""
    points = (checkpoint(1500, first_east_m), checkpoint(6000), checkpoint(10000))
    termini = (zone(ORIGIN, 0, ZoneKind.STAGE), zone(STAGE, 3500, ZoneKind.STAGE), zone(TOWN, 12000, ZoneKind.TERMINUS))
    return ZoneSet(1, termini, (Route("r1", ORIGIN, TOWN, points, 0.9),))


def replay(track: Track, first_east_m: float, config: dict[str, float] = CONFIG) -> Outcome:
    return through(v3(**config), track.positions, zone_set(first_east_m))


def legs(outcome: Outcome) -> list[tuple[str | None, str | None, str]]:
    return [(t["start_zone"], t["end_zone"], t["reason"]) for t in outcome.trips]


def noise(outcome: Outcome) -> list[tuple[str, str]]:
    return [(n["zone"], n["kind"]) for n in outcome.noise]


def slow_run_to_town() -> Track:
    """Through the far stage without stopping, then on to town too slowly for any first checkpoint window."""
    return Track(here=ALPHA).dwell(60).drive(north_m=12000, kmh=25).dwell(400)


def stay_at_the_far_stage() -> Track:
    return Track(here=ALPHA).dwell(60).drive(north_m=3500).dwell(400)


@pytest.mark.parametrize("first_east_m", [ON_ROAD, MOVED_OFF])
def test_a_run_to_town_is_the_same_trip_wherever_its_first_checkpoint_was_learned(first_east_m):
    outcome = replay(slow_run_to_town(), first_east_m)
    assert legs(outcome) == [(ORIGIN, TOWN, CloseReason.ARRIVED.value)]
    assert noise(outcome) == []


def test_the_routes_still_judge_a_run_that_missed_its_first_checkpoint():
    on_road, moved_off = (replay(slow_run_to_town(), m).trips[0] for m in (ON_ROAD, MOVED_OFF))
    assert on_road["checkpoints_passed"] == 3
    assert moved_off["checkpoints_passed"] == 2
    assert moved_off["checkpoints_total"] == 3


def test_with_the_yard_radius_off_a_run_that_misses_its_first_checkpoint_ends_as_noise_as_before():
    outcome = replay(slow_run_to_town(), MOVED_OFF, NO_PARK)
    assert legs(outcome) == []
    assert noise(outcome) == [(ORIGIN, NoiseKind.LOOP.value)]


def test_a_departure_still_inside_the_yard_radius_when_its_window_runs_out_is_noise():
    outcome = replay(Track(here=ALPHA).dwell(60).drive(east_m=2500).dwell(900), MOVED_OFF)
    assert legs(outcome) == []
    assert noise(outcome) == [(ORIGIN, NoiseKind.LOOP.value)]


def test_staying_in_another_terminus_after_travelling_as_far_as_a_trip_must_is_a_trip_the_routes_judge():
    outcome = replay(stay_at_the_far_stage(), MOVED_OFF)
    assert legs(outcome) == [(ORIGIN, STAGE, CloseReason.OFF_ROUTE_END.value)]
    assert noise(outcome) == []


def test_with_no_stay_entering_another_terminus_before_a_checkpoint_ends_the_departure_as_before():
    outcome = replay(stay_at_the_far_stage(), MOVED_OFF, NO_STAY)
    assert legs(outcome) == []
    assert noise(outcome) == [(ORIGIN, NoiseKind.LOOP.value)]


SOUTH = "South Terminus"


def out_and_back_through_the_origin() -> Track:
    """Six kilometres up the road and back, through the origin without stopping, and on to a terminus to the south."""
    return Track(here=ALPHA).dwell(60).drive(north_m=6000).drive(north_m=-14000).dwell(400)


def with_a_south_terminus() -> ZoneSet:
    points = (checkpoint(1500), checkpoint(6000), checkpoint(10000))
    termini = (
        zone(ORIGIN, 0, ZoneKind.STAGE),
        zone(TOWN, 12000, ZoneKind.TERMINUS),
        zone(SOUTH, -8000, ZoneKind.TERMINUS),
    )
    return ZoneSet(1, termini, (Route("r1", ORIGIN, TOWN, points, 0.9),))


@pytest.mark.parametrize("config", [CONFIG, NO_STAY], ids=["stay asked", "no stay"])
def test_a_trip_that_drives_back_through_its_origin_returned_there_whether_or_not_a_stay_is_asked(config):
    outcome = through(v3(**config), out_and_back_through_the_origin().positions, with_a_south_terminus())
    assert legs(outcome) == [
        (ORIGIN, ORIGIN, CloseReason.RETURNED_TO_ORIGIN.value),
        (ORIGIN, SOUTH, CloseReason.OFF_ROUTE_END.value),
    ]
