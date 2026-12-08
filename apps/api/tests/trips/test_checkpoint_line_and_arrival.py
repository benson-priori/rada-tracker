from dataclasses import replace
from datetime import timedelta

import pytest

from rada.core.geo import distance_m, nearest_on_line
from rada.trips.machine import MachineConfig
from rada.trips.routes import LOW_CHECKPOINTS, MISSING_LAST_CHECKPOINT, Checkpoint, Line, Progress, Route
from rada.trips.trip import iso
from rada.trips.zones import ZoneSet
from tests.trips.scenarios.cbd import through, v2, v3
from tests.trips.tracks import ALPHA, BASE, T0, Track, offset, zones

RADIUS_M = 100
RATIO = 0.8
STEP_S = 20
ROAD_M = 10000
MIDWAY = (1000, 3000, 5000, 9000)
"""Metres east of Alpha where a run of 10 km in 20 s steps falls between two fixes, 111 m from each."""


def line(from_east_m: float, to_east_m: float, north_m: float = 0.0, seconds: int = 20) -> Line:
    a, b = offset(BASE, east_m=from_east_m, north_m=north_m), offset(BASE, east_m=to_east_m, north_m=north_m)
    return Line(a[0], a[1], T0, b[0], b[1], T0 + timedelta(seconds=seconds))


def on_the_road(*east_m: float, last_north_m: float = 0.0) -> Route:
    points = [offset(ALPHA, east_m=e) for e in east_m[:-1]] + [offset(ALPHA, east_m=east_m[-1], north_m=last_north_m)]
    return Route("r1", "Alpha Stage", "Bravo Terminus", tuple(Checkpoint(*p) for p in points), 0.9)


def with_route(r: Route) -> ZoneSet:
    return replace(zones(), routes=(r,))


def sparse_run() -> list:
    return Track(here=ALPHA, step_s=STEP_S).dwell(60).drive(east_m=ROAD_M).dwell(60).positions


def test_the_nearest_point_of_a_line_is_its_share_of_the_way_and_how_far_it_is():
    beside = offset(BASE, east_m=100, north_m=30)
    share, m = nearest_on_line(*beside, *offset(BASE), *offset(BASE, east_m=400))

    assert share == pytest.approx(0.25, abs=1e-6)
    assert m == pytest.approx(30, abs=0.1)


def test_past_either_end_of_a_line_its_nearest_point_is_that_end():
    a, b = offset(BASE), offset(BASE, east_m=400)
    beyond = offset(BASE, east_m=700, north_m=40)

    share, m = nearest_on_line(*beyond, *a, *b)

    assert share == 1.0
    assert m == pytest.approx(distance_m(*beyond, *b), rel=1e-3)
    assert nearest_on_line(*offset(BASE, east_m=-50), *a, *b)[0] == 0.0


def test_a_line_from_a_point_to_itself_is_that_point():
    a = offset(BASE)
    here = offset(BASE, north_m=60)

    assert nearest_on_line(*here, *a, *a) == (0.0, pytest.approx(60, abs=0.1))


def test_a_line_between_fixes_either_side_of_a_checkpoint_passes_it_when_it_came_nearest():
    r = on_the_road(1000, 3000)

    assert r.crossed(line(900, 1300), RADIUS_M) == [(0, T0 + timedelta(seconds=5))]
    assert r.crossed(line(900, 1300, north_m=RADIUS_M + 5), RADIUS_M) == []


def test_a_line_passes_every_checkpoint_it_runs_by_in_route_order():
    r = on_the_road(1000, 1200, 3000)

    assert [i for i, _ in r.crossed(line(800, 1400), RADIUS_M)] == [0, 1]


def test_a_fix_keeps_the_time_it_passed_a_checkpoint_at_over_the_line_that_led_to_it():
    r = on_the_road(1000, 3000)
    p = Progress()
    p.see([r], *offset(BASE, east_m=1050), T0 + timedelta(seconds=20), RADIUS_M, line(700, 1050))

    assert p.passed == {r.checkpoints[0]: T0 + timedelta(seconds=20)}


def test_without_a_line_only_the_fixes_pass_checkpoints():
    r = on_the_road(1000, 3000)
    p = Progress()
    p.see([r], *offset(BASE, east_m=1111), T0, RADIUS_M)

    assert p.empty


def test_an_arrival_passes_the_last_checkpoint_nothing_else_did_at_the_arrival():
    r = on_the_road(1000, 3000, 5000, 9000)
    p = Progress()
    for k, e in enumerate((1000, 3000, 5000)):
        p.see([r], *offset(BASE, east_m=e), T0 + timedelta(minutes=k), RADIUS_M)
    until = T0 + timedelta(minutes=10)

    v = p.judge([r], until, RATIO, last_on_arrival=True)

    assert (v.passed, v.total, v.reasons) == (4, 4, ())
    assert v.checkpoints[-1]["passed_at"] == iso(until)
    assert p.judge([r], until, RATIO).reasons == (LOW_CHECKPOINTS, MISSING_LAST_CHECKPOINT)


def test_an_arrival_leaves_a_last_checkpoint_passed_on_the_road_at_its_own_time():
    r = on_the_road(1000, 3000)
    p = Progress()
    p.see([r], *offset(BASE, east_m=3000), T0, RADIUS_M)

    v = p.judge([r], T0 + timedelta(minutes=10), RATIO, last_on_arrival=True)

    assert v.checkpoints[-1]["passed_at"] == iso(T0)
    assert v.events == ({"type": "checkpoint", "at": iso(T0), "zone": None},)


def test_an_arrival_does_not_make_up_for_the_other_checkpoints_a_run_missed():
    r = on_the_road(1000, 3000, 5000, 9000)
    p = Progress()
    p.see([r], *offset(BASE, east_m=1000), T0, RADIUS_M)

    v = p.judge([r], T0 + timedelta(minutes=10), RATIO, last_on_arrival=True)

    assert (v.passed, v.reasons) == (2, (LOW_CHECKPOINTS,))


@pytest.mark.parametrize("engine", [v2, v3])
def test_fixes_that_fall_either_side_of_every_checkpoint_confirm_and_complete_the_run_only_with_the_line_on(engine):
    """With a route from the origin only its first checkpoint confirms a run, so without the line it is an excursion."""
    zone_set = with_route(on_the_road(*MIDWAY))
    fixes = sparse_run()
    assert all(distance_m(*offset(ALPHA, east_m=e), p.lat, p.lon) > RADIUS_M for e in MIDWAY for p in fixes)

    off = through(engine(), fixes, zone_set)
    [on] = through(engine(checkpoint_line_s=30), fixes, zone_set).trips
    too_far_apart = through(engine(checkpoint_line_s=STEP_S - 1), fixes, zone_set)

    assert (off.trips, len(off.noise)) == ([], 1)
    assert (too_far_apart.trips, len(too_far_apart.noise)) == ([], 1)
    assert (on["status"], on["reasons"], on["checkpoints_passed"]) == ("done", [], 4)
    passed = [c["passed_at"] for c in on["checkpoints"]]
    assert passed == sorted(passed)
    assert passed[0] > on["started_at"]


@pytest.mark.parametrize("engine", [v2, v3])
def test_a_run_that_comes_in_to_the_stage_by_another_road_passes_the_last_checkpoint_only_with_arrival_on(engine):
    road = Track(here=ALPHA).dwell(60).drive(east_m=ROAD_M).dwell(60).positions
    zone_set = with_route(on_the_road(1000, 3000, 6000, 8000, 9000, last_north_m=500))

    [off] = through(engine(), road, zone_set).trips
    [on] = through(engine(last_checkpoint_on_arrival=True), road, zone_set).trips

    assert (off["status"], off["reasons"]) == ("short", [MISSING_LAST_CHECKPOINT])
    assert (on["status"], on["reason"], on["reasons"], on["checkpoints_passed"]) == ("done", "arrived", [], 5)
    assert on["checkpoints"][-1]["passed_at"] == on["ended_at"]


def test_both_are_off_unless_a_config_asks():
    c = MachineConfig()

    assert (c.checkpoint_line_s, c.last_checkpoint_on_arrival) == (0.0, False)
