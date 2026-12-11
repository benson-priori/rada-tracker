from collections.abc import Callable

import pytest

from rada.trips.engines import TripEngine
from tests.trips.scenarios.cbd import through, v2, v3
from tests.trips.tracks import ALPHA, Track, zones

LATE = {"late_arrival_m": 5000.0}
ENGINES = pytest.mark.parametrize("engine", [v2, v3], ids=["v2", "v3"])


def stalled(then_east_m: float, stall_s: float = 900) -> Track:
    """Alpha, a short creep out, a stall in traffic past the first checkpoint window, then `then_east_m` on."""
    return (
        Track(here=ALPHA)
        .dwell(120)
        .drive(east_m=300)
        .dwell(stall_s, step_s=30)
        .drive(east_m=then_east_m)
        .dwell(900, step_s=30)
    )


def legs(engine: Callable[..., TripEngine], track: Track, **thresholds: float) -> list[tuple[str, str]]:
    trips = through(engine(**thresholds), track.positions, zones()).trips
    return [(t["start_zone"], t["end_zone"]) for t in trips]


@ENGINES
def test_a_departure_that_stalled_past_its_window_and_reached_another_terminus_is_a_trip_there(engine):
    assert legs(engine, stalled(9700), **LATE) == [("Alpha Stage", "Bravo Terminus")]


@ENGINES
def test_the_late_trip_starts_where_it_left_its_origin(engine):
    [trip] = through(engine(**LATE), stalled(9700).positions, zones()).trips

    assert trip["distance_m"] >= 9500


@ENGINES
def test_a_late_departure_that_comes_back_to_its_origin_stays_noise(engine):
    track = stalled(-300)

    assert legs(engine, track, **LATE) == legs(engine, track) == []


@ENGINES
def test_a_late_departure_that_lost_track_on_the_way_is_not_a_trip(engine):
    track = (
        Track(here=ALPHA)
        .dwell(120)
        .drive(east_m=300)
        .dwell(900, step_s=30)
        .gap(3600)
        .drive(east_m=9700)
        .dwell(900, step_s=30)
    )

    assert legs(engine, track, **LATE) == legs(engine, track)


@ENGINES
def test_with_the_rule_at_0_a_stalled_departure_is_dropped_as_before(engine):
    assert ("Alpha Stage", "Bravo Terminus") not in legs(engine, stalled(9700))
