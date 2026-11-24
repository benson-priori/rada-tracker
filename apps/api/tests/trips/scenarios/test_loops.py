"""The user, 2026-11-04: "a 2km run inside the cbd is not a trip: sometimes there is no spot in the sacco's designated
area, which forces a matatu to go up to globe roundabout and come back to see if there is a spot available, sometimes
this can happen severally".

Each loop is 2 km, which is past version 2's `confirm_travel_m`, so today every loop is a trip and four loops are four
trips. Under version 3 however many loops in a row are one noise run of kind `loop`, with `loops` counting them, and no
trip at all."""

import pytest

from tests.trips.scenarios.cbd import (
    Outcome,
    loops,
    route_over_the_loop,
    stage_zones,
    through,
    v2,
    v3,
)

TIMES = (1, 2, 3, 4)


def ran(engine, times: int, routes=()) -> Outcome:
    return through(engine, loops(times).positions, stage_zones(routes))


@pytest.mark.parametrize("times", TIMES)
def test_v2_counts_every_cbd_holding_loop_as_a_trip_back_to_its_origin(times: int):
    out = ran(v2(), times)

    assert out.reasons == ["returned_to_origin"] * times
    assert all(t["start_zone"] == t["end_zone"] == "CBD Stage" for t in out.trips)
    assert out.runs == []


@pytest.mark.parametrize("times", TIMES)
def test_v3_makes_one_noise_run_of_however_many_holding_loops_and_no_trip(times: int):
    out = ran(v3(), times)

    assert out.trips == []
    assert out.runs == [("loop", times)]
    [run] = out.noise
    assert run["zone"] == "CBD Stage"
    assert run["returned_at"] is not None
    assert run["distance_m"] > 1700 * times, "the run carries the metres of every loop it merged"


def test_v2_confirms_a_loop_as_a_trip_when_a_route_has_its_first_checkpoint_on_the_loop():
    out = ran(v2(), 1, (route_over_the_loop(),))

    assert out.trips and out.reasons == ["returned_to_origin"]


def test_v3_makes_no_trip_from_a_loop_that_passes_a_routes_first_checkpoint():
    out = ran(v3(), 1, (route_over_the_loop(),))

    assert out.trips == []
    assert out.runs == [("loop", 1)]


def test_v3_keeps_loops_apart_when_the_pause_between_them_is_longer_than_loop_merge_s():
    from tests.trips.scenarios.cbd import LOOP_MERGE_S

    out = through(v3(), loops(2, pause_s=LOOP_MERGE_S + 300).positions, stage_zones())

    assert out.trips == []
    assert out.runs == [("loop", 1), ("loop", 1)]
