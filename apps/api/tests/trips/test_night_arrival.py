from collections.abc import Callable
from typing import Any

import pytest

from rada.trips.engines import TripEngine
from tests.trips.scenarios.cbd import through, v2, v3
from tests.trips.tracks import BRAVO, MID, Track, zones

NIGHT = {"overnight_park_s": 4 * 3600.0, "overnight_start_m": 3000.0, "night_arrival": True}
ENGINES = pytest.mark.parametrize("engine", [v2, v3], ids=["v2", "v3"])


def out_and_home() -> Track:
    """A night parked at Mid, a stage that is not a terminus, a run to Bravo and a wait there, then back to Mid."""
    return Track(here=MID).dwell(8 * 3600, step_s=600).drive(east_m=5000).dwell(900, step_s=30).drive(east_m=-5000)


def closed(engine: Callable[..., TripEngine], track: Track, **thresholds: Any) -> list[tuple[str, str | None]]:
    trips = through(engine(**thresholds), track.positions, zones()).trips
    return [(t["start_zone"], t["end_zone"]) for t in trips]


@ENGINES
def test_a_trip_that_parks_for_the_night_where_the_vehicle_last_parked_overnight_arrived_there(engine):
    track = out_and_home().dwell(6 * 3600, step_s=600)
    trips = through(engine(**NIGHT), track.positions, zones()).trips

    assert [(t["start_zone"], t["end_zone"]) for t in trips] == [("Mid", "Bravo Terminus"), ("Bravo Terminus", "Mid")]
    assert trips[1]["reasons"] == []


@ENGINES
def test_a_tracker_that_falls_silent_once_parked_there_still_arrived(engine):
    track = out_and_home().dwell(120, step_s=30).gap(8 * 3600).dwell(600, step_s=60)
    assert closed(engine, track, **NIGHT)[:2] == [("Mid", "Bravo Terminus"), ("Bravo Terminus", "Mid")]


@ENGINES
def test_with_no_overnight_park_seen_the_run_is_left_to_the_fallback(engine):
    track = Track(here=BRAVO).dwell(900, step_s=30).drive(east_m=-5000).dwell(6 * 3600, step_s=600)
    assert closed(engine, track, **NIGHT) == closed(engine, track)


@ENGINES
def test_with_the_rule_off_a_trip_home_is_left_to_the_fallback(engine):
    track = out_and_home().dwell(6 * 3600, step_s=600)
    assert closed(engine, track, **(NIGHT | {"night_arrival": False})) == [
        ("Mid", "Bravo Terminus"),
        ("Bravo Terminus", None),
    ]


def test_on_version_3_the_overnight_park_comes_before_a_park_timing_out():
    track = out_and_home().dwell(6 * 3600, step_s=600)
    trips = closed(v3, track, **(NIGHT | {"park_radius_m": 1000.0}))

    assert trips == [("Mid", "Bravo Terminus"), ("Bravo Terminus", "Mid")]
