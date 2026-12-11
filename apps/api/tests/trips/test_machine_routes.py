import json
from dataclasses import replace
from typing import Any

import pytest

from rada.core.geo import distance_m
from rada.trips.machine import MachineConfig, State, TripMachine, run
from rada.trips.routes import Checkpoint, Route
from rada.trips.trip import iso, parse_time
from rada.trips.zones import Zone, ZoneSet
from tests.trips.scenarios.cbd import through, v2, v3
from tests.trips.tracks import ALPHA, T0, Track, offset, zones

A, B, C = "Alpha Stage", "Bravo Terminus", "Charlie Yard"
CHARLIE = offset(ALPHA, east_m=9000, north_m=4000)
ON_THE_ROAD = ((1000, 0), (3000, 0), (6000, 0), (9000, 0))
"""Checkpoints on the road east from Alpha to Bravo, in metres east and north of Alpha."""
FORK_TO_CHARLIE = ((1000, 0), (3000, 0), (6000, 0), (8500, 2000))
"""The same road to 6 km, then north towards Charlie, off the way to Bravo."""
FIRST = offset(ALPHA, *ON_THE_ROAD[0])


def route(id_: str, origin: str, destination: str, *points: tuple[float, float], confidence: float = 0.9) -> Route:
    return Route(id_, origin, destination, tuple(Checkpoint(*offset(ALPHA, e, n)) for e, n in points), confidence)


def with_routes(*routes: Route) -> ZoneSet:
    z = zones()
    return replace(z, zones=(*z.zones, Zone(C, CHARLIE[0], CHARLIE[1], 100, True)), routes=routes)


def machine(track: Track, zone_set: ZoneSet, config: MachineConfig | None = None) -> TripMachine:
    m = TripMachine(config or MachineConfig())
    for p in track.positions:
        m.observe(p, zone_set)
    return m


def at_alpha() -> Track:
    return Track(here=ALPHA).dwell(60)


def to_bravo() -> Track:
    return at_alpha().drive(east_m=10000).dwell(60)


def only_trip(track: Track, *routes: Route, config: MachineConfig | None = None) -> dict[str, Any]:
    trips, _, excursions = machine(track, with_routes(*routes), config).take()
    assert excursions == []
    [trip] = trips
    return trip


def verdict(trip: dict[str, Any]) -> tuple[Any, ...]:
    return (
        trip["status"],
        trip["reason"],
        trip["reasons"],
        trip.get("checkpoints_passed"),
        trip.get("checkpoints_total"),
    )


def kinds(trip: dict[str, Any]) -> list[str]:
    return [e["type"] for e in trip["events"]]


def stored(state: dict[str, Any]) -> dict[str, Any]:
    return json.loads(json.dumps(state))


def test_a_run_past_every_checkpoint_of_its_route_is_completed_with_each_first_passage_an_event_inside_the_trip():
    track = to_bravo()
    road = route("r1", A, B, *ON_THE_ROAD)
    trip = only_trip(track, road)
    assert verdict(trip) == ("done", "arrived", [], 4, 4)
    assert kinds(trip) == ["departed", "checkpoint", "checkpoint", "checkpoint", "checkpoint", "arrived"]
    first_within_radius = [
        next(p.time for p in track.positions if distance_m(c.lat, c.lon, p.lat, p.lon) <= 100) for c in road.checkpoints
    ]
    times = [parse_time(e["at"]) for e in trip["events"]]
    assert times[1:-1] == first_within_radius
    assert times == sorted(times)
    assert (times[0], times[-1]) == (parse_time(trip["started_at"]), parse_time(trip["ended_at"]))
    assert [e["zone"] for e in trip["events"]] == [A, None, None, None, None, B]
    assert trip["checkpoints"] == [
        {"lat": c.lat, "lon": c.lon, "passed_at": e["at"], "counted": True}
        for c, e in zip(road.checkpoints, trip["events"][1:-1], strict=True)
    ]
    assert stored(trip) == trip


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        (None, ("short", "arrived", ["low_checkpoints"], 3, 4)),
        (MachineConfig(checkpoint_ratio_completed=0.75), ("done", "arrived", [], 3, 4)),
        (MachineConfig(checkpoint_radius_m=600), ("done", "arrived", [], 4, 4)),
    ],
    ids=["default", "lower_ratio", "wider_radius"],
)
def test_a_run_that_misses_one_checkpoint_of_four_falls_short_of_the_configured_ratio(config, expected):
    one_off_the_road = route("r1", A, B, (1000, 0), (3000, 500), (6000, 0), (9000, 0))
    trip = only_trip(to_bravo(), one_off_the_road, config=config)
    assert verdict(trip) == expected
    assert kinds(trip).count("checkpoint") == expected[3]
    marks = [(c["passed_at"] is not None, c["counted"]) for c in trip["checkpoints"]]
    assert marks == [(True, True), (expected[3] == 4,) * 2, (True, True), (True, True)]


def test_four_of_five_in_order_meets_the_ratio_so_only_the_missed_last_checkpoint_makes_the_run_partial():
    last_off_the_road = route("r1", A, B, (1000, 0), (3000, 0), (6000, 0), (8000, 0), (9000, 500))
    trip = only_trip(to_bravo(), last_off_the_road)
    assert verdict(trip) == ("short", "arrived", ["missing_last_checkpoint"], 4, 5)


def test_a_run_to_a_terminus_none_of_its_origins_routes_ends_at_closes_off_route():
    trip = only_trip(to_bravo(), route("r1", A, C, *FORK_TO_CHARLIE))
    assert verdict(trip) == ("short", "off_route_end", ["off_route_end"], None, None)
    assert trip["end_zone"] == B
    assert kinds(trip) == ["departed", "closed"]
    assert "checkpoints" not in trip


def bravo_laid_over(was_terminus: bool) -> ZoneSet:
    """Bravo as a rules preview lays it over the set, a terminus of the proposal, where routes learn only to Charlie."""
    learned = with_routes(route("r1", A, C, *FORK_TO_CHARLIE))
    bravo = next(z for z in learned.zones if z.name == B)
    if not was_terminus:
        learned = replace(learned, zones=(*(z for z in learned.zones if z.name != B), replace(bravo, main=False)))
    return learned.with_termini([bravo])


@pytest.mark.parametrize("engine", [v2, v3])
def test_a_run_to_a_terminus_the_routes_never_had_the_chance_to_learn_arrives_where_one_they_did_is_off_route(engine):
    """Routes are learned from trips that end at the set's own termini, so none can end at one only a proposal adds:
    the run arrives there, as it would before routes were learned. At a terminus of the set's own it is off route."""
    [new] = through(engine(), to_bravo().positions, bravo_laid_over(was_terminus=False)).trips
    [own] = through(engine(), to_bravo().positions, bravo_laid_over(was_terminus=True)).trips
    assert (new["end_zone"], new["status"], new["reason"]) == (B, "done", "arrived")
    assert (own["end_zone"], own["status"], own["reason"]) == (B, "short", "off_route_end")
    assert "checkpoints" not in new


def test_only_the_routes_ending_where_the_run_arrived_judge_it():
    to_charlie = route("r0", A, C, *FORK_TO_CHARLIE, confidence=1)
    weak_to_bravo = route("r1", A, B, (1000, 0), (3000, 500), (6000, 500))
    trip = only_trip(to_bravo(), to_charlie, weak_to_bravo)
    assert verdict(trip) == ("short", "arrived", ["low_checkpoints", "missing_last_checkpoint"], 1, 3)


def test_of_two_routes_to_the_same_terminus_the_one_with_more_checkpoints_passed_in_order_judges_the_run():
    detour = route("r1", A, B, (1000, 0), (3000, 2000), (6000, 2000), confidence=0.95)
    road = route("r2", A, B, *ON_THE_ROAD, confidence=0.4)
    trip = only_trip(to_bravo(), detour, road)
    assert verdict(trip) == ("done", "arrived", [], 4, 4)
    assert [(c["lat"], c["lon"]) for c in trip["checkpoints"]] == [(c.lat, c.lon) for c in road.checkpoints]


def test_with_a_route_from_the_origin_only_its_first_checkpoint_confirms_so_travel_alone_is_an_excursion():
    first_off_the_road = route("r1", A, B, (1000, 500), (3000, 0), (6000, 0), (9000, 0))
    m = machine(at_alpha().drive(east_m=8000), with_routes(first_off_the_road))
    trips, _, excursions = m.take()
    assert trips == [] and [x["returned_at"] for x in excursions] == [None]
    assert excursions[0]["distance_m"] > MachineConfig().confirm_travel_m
    assert m.state is State.UNKNOWN


def test_passing_a_routes_first_checkpoint_confirms_a_run_before_it_travels_the_confirm_distance():
    out_and_back = at_alpha().drive(east_m=400).drive(east_m=-400).dwell(60)
    assert machine(out_and_back, zones()).take()[0] == []
    near_the_stage = route("r1", A, B, (400, 0), (3000, 0), (6000, 0), (9000, 0))
    trip = only_trip(out_and_back, near_the_stage)
    assert verdict(trip) == ("short", "returned_to_origin", ["returned_to_origin"], None, None)
    assert trip["end_zone"] == A


def test_routes_learned_only_from_another_terminus_leave_a_run_from_this_one_on_the_travel_rule():
    trip = only_trip(to_bravo(), route("r1", B, A, *reversed(ON_THE_ROAD)))
    assert verdict(trip) == ("done", "arrived", [], None, None)
    assert kinds(trip) == ["departed", "arrived"]


def a_day() -> Track:
    """An excursion short of the first checkpoint, a run out past two checkpoints and back, a stray ping, a run to
    Bravo, and a run from Bravo left open past two checkpoints of the way back."""
    return (
        at_alpha()
        .drive(east_m=400)
        .drive(east_m=-400)
        .dwell(60)
        .drive(east_m=3000)
        .drive(east_m=-3000)
        .dwell(60)
        .glitch(east_m=150)
        .dwell(30)
        .drive(east_m=10000)
        .dwell(60)
        .drive(east_m=-4000)
    )


def both_ways() -> ZoneSet:
    return with_routes(route("r1", A, B, *ON_THE_ROAD), route("r2", B, A, *reversed(ON_THE_ROAD)))


def test_a_machine_with_routes_stopped_at_any_ping_and_restored_from_its_state_ends_the_day_the_same():
    positions = a_day().positions
    whole = run(None, positions, both_ways())
    assert [(x.get("reason"), x.get("checkpoints_passed")) for x in whole.trips] == [
        ("returned_to_origin", None),
        ("arrived", 4),
        (None, None),
    ]
    assert len(whole.excursions) == 1
    back = both_ways().routes[1]
    assert [(lat, lon) for lat, lon, _ in whole.state["progress"]] == [(c.lat, c.lon) for c in back.checkpoints[:2]]
    for k in range(1, len(positions)):
        first = run(None, positions[:k], both_ways())
        cursor = (first.cursor_time, first.cursor_seq)
        rest = run(stored(first.state), positions[k:], both_ways(), cursor=cursor)
        assert rest.reset is None
        closed = [t for t in first.trips if t["status"] != "live"]
        assert closed + rest.trips == whole.trips, k
        assert first.events + rest.events == whole.events, k
        assert first.excursions + rest.excursions == whole.excursions, k
        assert (rest.cursor_time, rest.cursor_seq, rest.state) == (whole.cursor_time, whole.cursor_seq, whole.state), k


def test_a_trip_open_from_before_routes_were_learned_is_judged_on_the_checkpoints_it_passes_after():
    track = at_alpha().drive(east_m=2000)
    k = len(track.positions)
    positions = track.drive(east_m=8000).dwell(60).positions
    before = run(None, positions[:k], zones())
    assert before.state["state"] == "en_route"
    saved_before_routes = {key: v for key, v in stored(before.state).items() if key != "progress"}
    cursor = (before.cursor_time, before.cursor_seq)
    after = run(saved_before_routes, positions[k:], with_routes(route("r1", A, B, *ON_THE_ROAD)), cursor=cursor)
    assert after.reset is None
    [trip] = after.trips
    assert verdict(trip) == ("short", "arrived", ["low_checkpoints"], 3, 4)


def en_route() -> Track:
    return at_alpha().drive(east_m=3000)


@pytest.mark.parametrize(
    ("track", "progress"),
    [
        (at_alpha, [[*FIRST, iso(T0)]]),
        (en_route, [[91.0, 36.8, iso(T0)]]),
        (en_route, [[*FIRST, "2026-10-20T05:00:00"]]),
        (en_route, [[*FIRST]]),
        (en_route, {"r1": [[0, iso(T0)]]}),
    ],
    ids=["held_while_parked", "off_the_earth", "naive_time", "no_time", "keyed_by_route"],
)
def test_checkpoint_progress_the_machine_cannot_read_starts_it_fresh_and_says_why(track, progress):
    good = stored(run(None, track().positions, both_ways()).state)
    batch = run(good | {"progress": progress}, at_alpha().positions, both_ways())
    assert batch.reset == "state_invalid"
    assert batch.trips == [] and batch.state["state"] == "at_terminus" and batch.state["progress"] == []


DETOUR = MachineConfig(detour_ratio=2.0)


def test_a_run_that_misses_a_checkpoint_but_travels_about_the_routes_span_is_done_by_another_road():
    one_off_the_road = route("r1", A, B, (1000, 0), (3000, 500), (6000, 0), (9000, 0))
    trip = only_trip(to_bravo(), one_off_the_road, config=DETOUR)
    assert verdict(trip) == ("done", "arrived", [], 3, 4)
    assert [c["counted"] for c in trip["checkpoints"]] == [True, False, True, True]


def test_a_run_far_longer_than_the_routes_span_stays_short():
    short_route = route("r1", A, B, (1000, 0), (1500, 500), (2000, 0), (2500, 0))
    trip = only_trip(to_bravo(), short_route, config=DETOUR)
    assert verdict(trip) == ("short", "arrived", ["low_checkpoints"], 3, 4)


def test_without_the_setting_a_run_by_another_road_stays_short():
    one_off_the_road = route("r1", A, B, (1000, 0), (3000, 500), (6000, 0), (9000, 0))
    assert verdict(only_trip(to_bravo(), one_off_the_road)) == ("short", "arrived", ["low_checkpoints"], 3, 4)
    assert MachineConfig().detour_ratio == 0.0 and "detour_ratio" in MachineConfig.seeded


def test_another_road_is_at_least_the_routes_span_and_at_most_the_ratio_times_it():
    r = route("r1", A, B, (0, 0), (3000, 0), (3000, 4000))
    assert r.span_m == pytest.approx(7000, rel=0.01)
    span = r.span_m
    assert [r.by_another_road(m, 2.0) for m in (span - 1, span, 2 * span, 2 * span + 1)] == [False, True, True, False]
    assert not r.by_another_road(span, 0.0)


SPAN = MachineConfig(route_span_ratio=3.0)
THE_LONG_WAY = ((1000, 0), (1000, 15000), (9000, 15000), (9000, 0))
"""A route from Alpha to Bravo learned from a run out 15 km north and back, nearly four times the line between them."""


def test_a_route_that_winds_far_beyond_the_line_between_its_ends_does_not_judge_a_run_straight_between_them():
    trip = only_trip(to_bravo(), route("r1", A, B, *THE_LONG_WAY), config=SPAN)
    assert verdict(trip)[:3] == ("done", "arrived", [])
    assert not trip.get("checkpoints_total")


def test_without_the_setting_the_route_the_long_way_judges_and_the_run_stays_short():
    trip = only_trip(to_bravo(), route("r1", A, B, *THE_LONG_WAY))
    assert verdict(trip) == ("short", "arrived", ["low_checkpoints"], 2, 4)
    assert MachineConfig().route_span_ratio == 0.0 and "route_span_ratio" in MachineConfig.seeded


def test_a_route_within_the_ratio_still_judges_a_run_that_misses_its_checkpoints():
    one_off_the_road = route("r1", A, B, (1000, 0), (3000, 500), (6000, 0), (9000, 0))
    assert verdict(only_trip(to_bravo(), one_off_the_road, config=SPAN)) == (
        "short",
        "arrived",
        ["low_checkpoints"],
        3,
        4,
    )


def test_a_route_winds_when_its_span_is_more_than_the_ratio_times_the_line_between_its_ends():
    r = route("r1", A, B, (0, 0), (3000, 0), (3000, 4000))
    span = r.span_m
    assert [r.winds(span / 3 + 1, 3.0), r.winds(span / 3 - 1, 3.0), r.winds(1, 0.0)] == [False, True, False]
    gone = route("r2", A, "Gone Stage", *THE_LONG_WAY)
    long_way = route("r3", A, B, *THE_LONG_WAY)
    assert with_routes().straight([gone, long_way], 3.0) == (gone,)
    assert with_routes().straight([gone, long_way], 0.0) == (gone, long_way)
