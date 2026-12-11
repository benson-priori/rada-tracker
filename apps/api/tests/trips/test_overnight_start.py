from collections.abc import Callable

import pytest

from rada.trips.engines import TripEngine
from tests.trips.scenarios.cbd import through, v2, v3
from tests.trips.tracks import MID, Track, zones

NIGHT = {"overnight_park_s": 4 * 3600.0, "overnight_start_m": 3000.0}
ENGINES = pytest.mark.parametrize("engine", [v2, v3], ids=["v2", "v3"])


def overnight(then_east_m: float = 5000, park_step_s: int = 600) -> Track:
    """A night parked at Mid, a stage that is not a terminus, then `then_east_m` on towards Bravo and a wait there."""
    return Track(here=MID).dwell(8 * 3600, step_s=park_step_s).drive(east_m=then_east_m).dwell(900, step_s=30)


def legs(engine: Callable[..., TripEngine], track: Track, **thresholds: float) -> list[tuple[str, str]]:
    trips = through(engine(**thresholds), track.positions, zones()).trips
    return [(t["start_zone"], t["end_zone"]) for t in trips]


@ENGINES
def test_a_run_out_of_the_overnight_park_that_reaches_a_terminus_is_a_trip_from_the_park(engine):
    assert legs(engine, overnight(), **NIGHT) == [("Mid", "Bravo Terminus")]


@ENGINES
def test_a_tracker_that_reports_hourly_while_parked_still_parked_there(engine):
    assert legs(engine, overnight(park_step_s=3600), **NIGHT) == [("Mid", "Bravo Terminus")]


@ENGINES
def test_a_run_shorter_than_the_start_distance_is_not_a_trip(engine):
    assert legs(engine, overnight(), **(NIGHT | {"overnight_start_m": 8000.0})) == []


@ENGINES
def test_a_run_out_of_the_park_that_never_reaches_a_terminus_leaves_nothing(engine):
    track = Track(here=MID).dwell(8 * 3600, step_s=600).drive(east_m=3000).dwell(4 * 3600, step_s=600)
    outcome = through(engine(**NIGHT), track.positions, zones())

    assert (outcome.trips, outcome.noise) == ([], [])


@ENGINES
def test_a_run_that_lost_track_on_the_way_is_not_a_trip(engine):
    track = Track(here=MID).dwell(8 * 3600, step_s=600).drive(east_m=2000).gap(3600).drive(east_m=3000)
    assert legs(engine, track.dwell(900, step_s=30), **NIGHT) == []


@ENGINES
def test_the_run_survives_a_batch_boundary(engine):
    track, built = overnight(), engine(**NIGHT)
    half = len(track.positions) - 150
    first = built.run(None, track.positions[:half], zones())
    second = built.run(first.state, track.positions[half:], zones())
    closed, _ = built.cut(second.state)
    trips = [t for t in first.trips + second.trips if t["status"] != "live"] + closed

    assert [(t["start_zone"], t["end_zone"]) for t in trips] == [("Mid", "Bravo Terminus")]


@ENGINES
def test_with_the_rules_off_a_run_out_of_a_stage_is_no_trip_as_before(engine):
    assert legs(engine, overnight()) == []
