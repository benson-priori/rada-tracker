import json
import random
from datetime import datetime, timedelta
from itertools import combinations, pairwise
from math import nan

import pytest

from rada.trips.routes import LOW_CHECKPOINTS, MISSING_LAST_CHECKPOINT, Checkpoint, Progress, Route, in_order
from rada.trips.trip import iso
from tests.trips.tracks import BASE, T0, offset

RADIUS_M = 50
RATIO = 0.8


def grid(n: int) -> tuple[Checkpoint, ...]:
    return tuple(Checkpoint(*offset(BASE, east_m=1000 * (i + 1))) for i in range(n))


def route(rid: str = "r1", n: int = 5, confidence: float = 0.9) -> Route:
    return Route(rid, "Alpha", "Bravo", grid(n), confidence)


def at(minute: int) -> datetime:
    return T0 + timedelta(minutes=minute)


def drive(progress: Progress, routes: list[Route], cells, start: int = 0) -> None:
    for k, i in enumerate(cells):
        progress.see(routes, *offset(BASE, east_m=1000 * (i + 1) + 10), at(start + k), RADIUS_M)


def saved(c: Checkpoint, minute: int) -> list[object]:
    return [c.lat, c.lon, iso(at(minute))]


@pytest.mark.parametrize(
    "bad",
    [
        {"id": ""},
        {"origin": ""},
        {"destination": ""},
        {"destination": "Alpha"},
        {"checkpoints": grid(1)},
        {"checkpoints": grid(9)},
        {"confidence": -0.01},
        {"confidence": 1.01},
    ],
)
def test_an_invalid_route_is_refused(bad):
    fields = {"id": "r1", "origin": "Alpha", "destination": "Bravo", "checkpoints": grid(3), "confidence": 0.5} | bad

    with pytest.raises(ValueError, match="route_invalid"):
        Route(**fields)


@pytest.mark.parametrize("confidence", [0.0, 1.0])
def test_two_checkpoints_and_either_confidence_bound_are_a_valid_route(confidence):
    assert Route("r1", "Alpha", "Bravo", grid(2), confidence).confidence == confidence


def test_eight_checkpoints_the_most_the_database_keeps_are_a_valid_route():
    assert route(n=8).checkpoints == grid(8)


@pytest.mark.parametrize(("lat", "lon"), [(90.5, 36.8), (-90.5, 36.8), (-1.28, 180.5), (-1.28, -180.5), (nan, 36.8)])
def test_a_checkpoint_off_the_earth_is_refused(lat, lon):
    with pytest.raises(ValueError, match="route_invalid"):
        Checkpoint(lat, lon)


def test_an_engine_row_with_more_checkpoints_than_the_database_keeps_is_refused():
    row = {"id": "r1", "origin": "z1", "destination": "z2", "confidence": 0.5}
    checkpoints = [{"lat": -1.0, "lon": 36.0 + i / 100} for i in range(9)]

    with pytest.raises(ValueError, match="route_invalid"):
        Route.from_engine(row | {"checkpoints": checkpoints}, {"z1": "Alpha", "z2": "Bravo"})


def test_the_engine_row_names_its_ends_through_the_set_and_reads_numbers_as_floats():
    row = {
        "id": 7,
        "origin": "z1",
        "destination": "z2",
        "confidence": 1,
        "checkpoints": [{"lat": -1, "lon": 36}, {"lat": -1.5, "lon": 36.5}],
    }

    r = Route.from_engine(row, {"z1": "Kencom", "z2": "Ngong"})

    assert r == Route("7", "Kencom", "Ngong", (Checkpoint(-1.0, 36.0), Checkpoint(-1.5, 36.5)), 1.0)
    assert all(isinstance(v, float) for c in r.checkpoints for v in (c.lat, c.lon))


def test_near_is_inclusive_of_points_inside_the_radius_and_none_beyond():
    r = route(n=3)
    first = (r.checkpoints[0].lat, r.checkpoints[0].lon)

    assert r.near(*first, RADIUS_M) == [0]
    assert r.near(*offset(first, east_m=49), RADIUS_M) == [0]
    assert r.near(*offset(first, east_m=51), RADIUS_M) == []
    assert r.near(*offset(first, east_m=500), RADIUS_M) == []


def test_the_latitude_shortcut_never_drops_a_checkpoint_due_north_inside_the_radius():
    r = route(n=3)
    first = (r.checkpoints[0].lat, r.checkpoints[0].lon)

    assert r.near(*offset(first, north_m=49.9), RADIUS_M) == [0]
    assert r.near(*offset(first, north_m=-49.9), RADIUS_M) == [0]
    assert r.near(*offset(first, north_m=50.1), RADIUS_M) == []


def test_near_gives_every_checkpoint_in_reach_in_route_order():
    close = Route("r1", "Alpha", "Bravo", (Checkpoint(*BASE), Checkpoint(*offset(BASE, east_m=30))), 0.5)

    assert close.near(*offset(BASE, east_m=15), RADIUS_M) == [0, 1]


@pytest.mark.parametrize(
    ("indices", "run"),
    [
        ([], ()),
        ([0, 1, 2, 3], (0, 1, 2, 3)),
        ([3, 2, 1, 0], (3,)),
        ([0, 2, 1, 3], (0, 2, 3)),
        ([1, 0, 2], (1, 2)),
        ([3, 0, 1, 2], (0, 1, 2)),
        ([1, 1, 1], (1,)),
    ],
)
def test_in_order_is_the_longest_strictly_rising_run_and_of_equal_runs_the_one_passed_first(indices, run):
    assert in_order(indices) == run


def test_in_order_is_what_trying_every_run_gives():
    rng = random.Random(20261103)
    for _ in range(500):
        indices = rng.sample(range(8), rng.randint(0, 8))
        rising = (
            tuple(indices[k] for k in ks)
            for size in range(len(indices), -1, -1)
            for ks in combinations(range(len(indices)), size)
            if all(indices[a] < indices[b] for a, b in pairwise(ks))
        )
        assert in_order(indices) == next(rising), indices


def test_a_new_progress_is_empty_and_a_pass_far_from_every_checkpoint_keeps_no_entry():
    p = Progress()
    assert p.empty

    p.see([route()], *offset(BASE, north_m=500), at(0), RADIUS_M)

    assert p.empty and p.passed == {}


def test_only_the_first_passage_of_a_checkpoint_is_kept():
    p = Progress()

    drive(p, [route()], [0, 1])
    drive(p, [route()], [0], start=5)

    assert p.passed == {grid(2)[0]: at(0), grid(2)[1]: at(1)}
    assert not p.empty


def test_routes_sharing_a_checkpoint_share_its_first_passage():
    short, long = route("short", n=2), route("long", n=4)
    p = Progress()

    drive(p, [short, long], [0, 1, 2])

    assert p.passed == dict(zip(grid(3), [at(0), at(1), at(2)], strict=True))
    assert (p.judge([short], at(10), RATIO).passed, p.judge([long], at(10), RATIO).passed) == (2, 3)


def test_reached_first_needs_the_first_checkpoint_of_one_of_the_routes_given():
    r = route()
    back = Route("back", "Bravo", "Alpha", tuple(reversed(grid(5))), 0.9)
    p = Progress()

    drive(p, [r], [1, 2])
    assert not p.reached_first([r])

    drive(p, [r], [0], start=3)
    assert p.reached_first([r])
    assert p.reached_first([route("republished")])
    assert not p.reached_first([back])


def test_a_route_republished_under_a_new_id_is_judged_on_the_passages_seen_before():
    before, after = route("r1"), route("r9")
    p = Progress()

    drive(p, [before], [0, 1])
    drive(p, [after], [2, 3, 4], start=2)

    v = p.judge([after], at(10), RATIO)
    assert (v.route, v.passed, v.total, v.reasons) == (after, 5, 5, ())


def test_a_route_relearned_at_moved_positions_starts_with_the_moved_checkpoints_unpassed():
    moved = tuple(Checkpoint(*offset((c.lat, c.lon), north_m=200)) for c in grid(5)[2:])
    relearned = Route("r9", "Alpha", "Bravo", (*grid(2), *moved), 0.9)
    p = Progress()
    drive(p, [route()], [0, 1, 2])

    v = p.judge([relearned], at(10), RATIO)

    assert [c["passed_at"] for c in v.checkpoints] == [iso(at(0)), iso(at(1)), None, None, None]
    assert (v.passed, v.reasons) == (2, (LOW_CHECKPOINTS, MISSING_LAST_CHECKPOINT))


def test_four_of_five_in_order_with_the_last_is_a_clean_verdict():
    r = route(n=5)
    p = Progress()
    drive(p, [r], [0, 1, 2, 4])

    v = p.judge([r], at(10), RATIO)

    assert (v.route, v.passed, v.total, v.reasons) == (r, 4, 5, ())


def test_three_of_four_falls_below_eighty_percent():
    r = route(n=4)
    p = Progress()
    drive(p, [r], [0, 1, 3])

    v = p.judge([r], at(10), RATIO)

    assert (v.passed, v.total, v.reasons) == (3, 4, (LOW_CHECKPOINTS,))


def test_enough_checkpoints_without_the_last_one_is_missing_the_last():
    r = route(n=5)
    p = Progress()
    drive(p, [r], [0, 1, 2, 3])

    assert p.judge([r], at(10), RATIO).reasons == (MISSING_LAST_CHECKPOINT,)


def test_a_checkpoint_passed_out_of_order_counts_against_the_trip():
    r = route(n=5)
    p = Progress()
    drive(p, [r], [0, 2, 1, 3, 4])

    v = p.judge([r], at(10), RATIO)

    assert (v.passed, v.reasons) == (4, ())
    assert len(v.events) == 5


def test_each_checkpoint_is_marked_with_its_first_passage_and_whether_the_run_judged_counts_it():
    r = route(n=6)
    p = Progress()
    drive(p, [r], [0, 2, 1, 3, 5])

    v = p.judge([r], at(10), RATIO)

    passed_at = [at(0), at(2), at(1), at(3), None, at(4)]
    assert v.checkpoints == tuple(
        {"lat": c.lat, "lon": c.lon, "passed_at": t and iso(t), "counted": counted}
        for c, t, counted in zip(r.checkpoints, passed_at, [True, False, True, True, False, True], strict=True)
    )
    assert (v.passed, v.total) == (4, 6)


def test_the_marks_agree_with_the_count_whatever_the_passages_and_the_arrival():
    rng = random.Random(20261103)
    for _ in range(300):
        r = route(n=rng.randint(2, 8))
        p = Progress()
        cells = rng.sample(range(len(r.checkpoints)), rng.randint(0, len(r.checkpoints)))
        drive(p, [r], cells)
        until = at(rng.randint(0, 8))

        v = p.judge([r], until, RATIO)

        before = [(i, at(k)) for k, i in enumerate(cells) if at(k) <= until]
        assert all(c.keys() == {"lat", "lon", "passed_at", "counted"} for c in v.checkpoints)
        assert [(c["lat"], c["lon"]) for c in v.checkpoints] == [(c.lat, c.lon) for c in r.checkpoints]
        assert [c["passed_at"] for c in v.checkpoints] == [
            next((iso(t) for j, t in before if j == i), None) for i in range(len(r.checkpoints))
        ]
        assert v.passed == len(in_order([i for i, _ in before])) == sum(c["counted"] for c in v.checkpoints)
        counted = sorted((c["passed_at"], i) for i, c in enumerate(v.checkpoints) if c["counted"])
        assert [i for _, i in counted] == sorted(i for _, i in counted)
        assert (LOW_CHECKPOINTS in v.reasons) == (v.passed < RATIO * v.total)


def test_no_checkpoint_passed_is_low_and_missing_the_last():
    r = route(n=5)

    v = Progress().judge([r], at(10), RATIO)

    assert (v.passed, v.reasons, v.events) == (0, (LOW_CHECKPOINTS, MISSING_LAST_CHECKPOINT), ())
    assert [(c["passed_at"], c["counted"]) for c in v.checkpoints] == [(None, False)] * 5


def test_more_checkpoints_in_order_beats_a_more_confident_route():
    east = route("east", confidence=0.5)
    west = Route("west", "Alpha", "Bravo", tuple(reversed(grid(5))), 0.99)
    p = Progress()
    drive(p, [east, west], range(5))

    assert p.judge([west, east], at(10), RATIO).route == east


def test_on_equal_checkpoints_the_more_confident_route_wins_then_the_lower_id():
    unsure, sure = route("m", confidence=0.4), route("z", confidence=0.9)
    b, a = route("b", confidence=0.7), route("a", confidence=0.7)
    p = Progress()
    drive(p, [unsure, sure, b, a], range(5))

    assert p.judge([unsure, sure], at(10), RATIO).route == sure
    assert p.judge([b, a], at(10), RATIO).route == a


def test_passages_after_the_arrival_do_not_count():
    r = route(n=5)
    p = Progress()
    drive(p, [r], range(5))

    v = p.judge([r], at(2), RATIO)

    assert (v.passed, v.reasons) == (3, (LOW_CHECKPOINTS, MISSING_LAST_CHECKPOINT))
    assert v.events == tuple({"type": "checkpoint", "at": iso(at(m)), "zone": None} for m in range(3))
    assert [c["passed_at"] for c in v.checkpoints] == [iso(at(0)), iso(at(1)), iso(at(2)), None, None]


def test_a_saved_checkpoint_the_route_lacks_is_never_counted():
    r = route(n=2)
    p = Progress.from_state([saved(grid(2)[0], 0), saved(grid(2)[1], 1), saved(grid(5)[4], 2)])

    v = p.judge([r], at(10), RATIO)

    assert (v.passed, v.total, v.reasons, len(v.events)) == (2, 2, (), 2)
    assert len(v.checkpoints) == 2


def test_the_state_survives_json_and_reads_back_equal():
    p = Progress()
    drive(p, [route("short", n=2), route("long", n=4)], [0, 1, 2])

    back = Progress.from_state(json.loads(json.dumps(p.to_state())))

    assert back.passed == p.passed


def test_a_state_saved_before_routes_were_judged_is_empty():
    p = Progress.from_state(None)

    assert p.empty and p.passed == {}


FIRST = grid(1)[0]


@pytest.mark.parametrize(
    "state",
    [
        {"r1": [[0, iso(at(0))]]},
        [[91.0, 36.8, iso(at(0))]],
        [[FIRST.lat, FIRST.lon]],
        [[FIRST.lat, "east", iso(at(0))]],
        [saved(FIRST, 0), saved(FIRST, 1)],
        [{"lat": FIRST.lat, "lon": FIRST.lon, "at": iso(at(0))}],
    ],
    ids=["keyed_by_route", "off_the_earth", "no_time", "not_a_number", "saved_twice", "not_a_list"],
)
def test_a_saved_progress_it_cannot_read_is_refused(state):
    with pytest.raises(ValueError, match="progress_invalid"):
        Progress.from_state(state)


def test_a_saved_time_without_a_timezone_is_refused():
    with pytest.raises(ValueError, match="time_naive"):
        Progress.from_state([[FIRST.lat, FIRST.lon, "2026-10-20T05:00:00"]])
