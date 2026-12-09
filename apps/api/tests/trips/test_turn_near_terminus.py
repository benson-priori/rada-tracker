from collections.abc import Callable

import pytest

from rada.trips.engines import TripEngine
from rada.trips.trip import parse_time
from tests.trips.scenarios.cbd import through, v2, v3
from tests.trips.tracks import ALPHA, Track, zones

TURN = {"stage_turn_m": 1500.0, "turn_reach_m": 700.0}
ENGINES = pytest.mark.parametrize("engine", [v2, v3], ids=["v2", "v3"])


def out_and_back(short_of_bravo_m: float, wait_s: float = 300) -> Track:
    """Alpha to within `short_of_bravo_m` of Bravo's centre, a wait there, and back to Alpha."""
    return (
        Track(here=ALPHA)
        .dwell(120)
        .drive(east_m=10000 - short_of_bravo_m)
        .dwell(wait_s, step_s=30)
        .drive(east_m=-(10000 - short_of_bravo_m))
        .dwell(600, step_s=30)
    )


def legs(engine: Callable[..., TripEngine], track: Track, **thresholds: float) -> list[tuple[str, str, str, str]]:
    trips = through(engine(**thresholds), track.positions, zones()).trips
    return [(t["start_zone"], t["end_zone"], t["status"], t["reason"]) for t in trips]


@ENGINES
def test_a_run_that_turns_for_home_near_a_far_terminus_arrived_there_and_departs_from_it(engine):
    assert legs(engine, out_and_back(400), **TURN) == [
        ("Alpha Stage", "Bravo Terminus", "done", "arrived"),
        ("Bravo Terminus", "Alpha Stage", "done", "arrived"),
    ]


@ENGINES
def test_the_first_leg_ends_when_it_got_farthest_and_the_way_back_starts_there(engine):
    first, back = through(engine(**TURN), out_and_back(400).positions, zones()).trips

    assert first["ended_at"] == back["started_at"]
    assert parse_time(first["ended_at"]) < parse_time(back["ended_at"])
    assert 9000 <= first["distance_m"] <= 10000
    assert 9000 <= back["distance_m"] <= 10000


@ENGINES
def test_a_turn_farther_than_the_reach_from_any_terminus_leaves_the_run_whole(engine):
    [trip] = legs(engine, out_and_back(900), **TURN)

    assert trip[:2] == ("Alpha Stage", "Alpha Stage")


@ENGINES
def test_with_the_reach_at_0_a_turn_near_a_terminus_leaves_the_run_whole_as_before(engine):
    track = out_and_back(400)

    assert legs(engine, track, stage_turn_m=1500.0) == legs(engine, track)
    [trip] = legs(engine, track)
    assert trip[:2] == ("Alpha Stage", "Alpha Stage")
