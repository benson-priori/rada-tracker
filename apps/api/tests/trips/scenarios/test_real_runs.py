"""The other half of the bar: version 3 drops noise without dropping work. A real run to the far terminus is still a
trip, and a real turn-back well beyond `loop_max_m` is still a return trip, under both engines and with the same ends,
so nothing that earns a fare is lost to the loop rule."""

import pytest

from tests.trips.scenarios.cbd import (
    LOOP_MAX_M,
    real_run,
    route_over_the_loop,
    stage_zones,
    through,
    turn_back,
    v2,
    v3,
)

ENGINES = {"v2": v2, "v3": v3}


@pytest.mark.parametrize("engine", list(ENGINES), ids=list(ENGINES))
def test_a_real_run_to_the_far_terminus_is_a_trip_under_both_engines(engine: str):
    out = through(ENGINES[engine](), real_run().positions, stage_zones())

    [trip] = out.trips
    assert (trip["status"], trip["reason"]) == ("done", "arrived")
    assert (trip["start_zone"], trip["end_zone"]) == ("CBD Stage", "Dagoretti Terminus")
    assert out.runs == []


@pytest.mark.parametrize("engine", list(ENGINES), ids=list(ENGINES))
def test_a_real_run_on_a_learned_route_is_a_trip_under_both_engines(engine: str):
    out = through(ENGINES[engine](), real_run().positions, stage_zones((route_over_the_loop(),)))

    [trip] = out.trips
    assert trip["reason"] == "arrived"
    assert (trip["start_zone"], trip["end_zone"]) == ("CBD Stage", "Dagoretti Terminus")


@pytest.mark.parametrize("engine", list(ENGINES), ids=list(ENGINES))
def test_a_turn_back_beyond_the_loop_limit_is_still_a_return_trip_under_both_engines(engine: str):
    out = through(ENGINES[engine](), turn_back(4000).positions, stage_zones())

    [trip] = out.trips
    assert trip["reason"] == "returned_to_origin"
    assert trip["far_point"]["m"] > LOOP_MAX_M
    assert out.runs == []


def test_v3_turns_at_the_loop_limit_divide_the_same_track_into_noise_and_a_trip():
    """Just inside the limit is a loop, just outside it is a return trip: the one rule that tells them apart."""
    inside = through(v3(), turn_back(LOOP_MAX_M - 400).positions, stage_zones())
    outside = through(v3(), turn_back(LOOP_MAX_M + 400).positions, stage_zones())

    assert (inside.trips, inside.runs) == ([], [("loop", 1)])
    assert outside.runs == [] and [t["reason"] for t in outside.trips] == ["returned_to_origin"]
