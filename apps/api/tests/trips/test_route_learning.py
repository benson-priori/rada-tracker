import random
from dataclasses import replace
from datetime import timedelta
from itertools import pairwise
from uuid import UUID, uuid4

import pytest

from rada.core.geo import distance_m
from rada.core.opday import NAIROBI
from rada.trips import route_learning
from rada.trips.machine import MachineConfig, TripMachine
from rada.trips.models import LearningTrip
from rada.trips.outings import NoiseConfig
from rada.trips.positions import Position
from rada.trips.route_learning import Layout, LearnedRoute, fixes, gather, plan, runs
from rada.trips.routes import Progress, Route
from tests.trips.tracks import ALPHA, BRAVO, METRES_PER_DEGREE, MID, T0, Track, offset, zones

A, M, B = str(uuid4()), str(uuid4()), str(uuid4())
V1, V2 = uuid4(), uuid4()
CONFIG = MachineConfig()
V2_LOOPS = CONFIG.loop_max_m
"""Version 2 records no loops, so its clearance is zero and its routes are the ones it learns today."""
LOOPS = NoiseConfig().loop_max_m
"""Version 3's loop radius, read from the engine config; the learning takes no second constant for it."""
PAYLOAD_KEYS = {"origin", "destination", "confidence", "trips_seen", "days_seen", "vehicles_seen", "checkpoints"}


def zone(id: str, name: str, at: tuple[float, float], main: bool, radius_m: int = 100) -> dict:
    return {"id": id, "name": name, "lat": at[0], "lon": at[1], "radius_m": radius_m, "main": main}


ZONES = [zone(A, "Alpha Stage", ALPHA, True), zone(M, "Mid", MID, False), zone(B, "Bravo Terminus", BRAVO, True)]
LAYOUT = Layout.from_engine(3, ZONES, [])
NAMES = {A: "Alpha Stage", B: "Bravo Terminus"}


def driven(
    day: int, legs: list[tuple[float, float]], here=ALPHA, ends=("Alpha Stage", "Bravo Terminus"), vehicle=V1, hour=0
) -> tuple[LearningTrip, list[Position]]:
    track = Track(at=T0 + timedelta(days=day, hours=hour), here=here)
    for east, north in legs:
        track.drive(east_m=east, north_m=north)
    p = track.positions
    return LearningTrip(uuid4(), vehicle, p[0].time, p[-1].time, *ends, 3), p


def learned(trips: list[tuple[LearningTrip, list[Position]]], layout: Layout = LAYOUT, loop_max_m: float = LOOPS):
    found = runs(layout, [t for t, _ in trips])
    return plan(layout, found, {t.id: fixes(p, CONFIG) for t, p in trips}, loop_max_m)


def straight(days: int = 3, **kw) -> list[tuple[LearningTrip, list[Position]]]:
    return [driven(d, [(10000, 0)], **kw) for d in range(days)]


def back(days: int = 3) -> list[tuple[LearningTrip, list[Position]]]:
    return [driven(d, [(-10000, 0)], here=BRAVO, ends=("Bravo Terminus", "Alpha Stage"), hour=2) for d in range(days)]


def along(lat: float, lon: float) -> float:
    return distance_m(ALPHA[0], ALPHA[1], lat, lon)


def published(*routes: LearnedRoute) -> list[dict]:
    """The routes as `fleet.zone_set_for_engine` reads them back once published."""
    return [
        {
            "id": str(uuid4()),
            "origin": r.origin,
            "destination": r.destination,
            "confidence": r.confidence,
            "checkpoints": [{"lat": lat, "lon": lon} for lat, lon in r.checkpoints],
        }
        for r in routes
    ]


def stored(r: LearnedRoute) -> tuple:
    """What `fleet.zone_routes_auto_publish` compares to tell whether the routes changed."""
    return r.origin, r.destination, round(r.confidence, 3), r.checkpoints


def north(route: LearnedRoute, metres: float) -> tuple[tuple[float, float], ...]:
    return tuple(offset(c, north_m=metres) for c in route.checkpoints)


def test_a_pair_run_on_three_days_is_a_route_between_the_termini_ids_with_checkpoints_in_driving_order():
    result = learned(straight(3))

    [route] = result.routes
    assert (route.origin, route.destination, result.version, result.skipped) == (A, B, 3, 0)
    assert (route.trips_seen, route.days_seen, route.vehicles_seen) == (3, 3, 1)
    assert route.confidence == round(3 / 7, 3)
    assert 5 <= len(route.checkpoints) <= 8
    ats = [along(*c) for c in route.checkpoints]
    assert ats == sorted(ats)
    assert all(b - a >= route_learning.MIN_GAP_M for a, b in pairwise(ats))
    assert all(LAYOUT.clear(*c, route_learning.CLEAR_M) for c in route.checkpoints)


def test_two_days_are_not_enough_and_each_direction_is_its_own_route():
    assert learned(straight(2)).routes == ()

    routes = learned(straight(3) + back()).routes

    assert [(r.origin, r.destination) for r in routes] == sorted([(A, B), (B, A)])
    [there] = [r for r in routes if r.origin == A]
    [home] = [r for r in routes if r.origin == B]
    assert [along(*c) for c in there.checkpoints] == sorted(along(*c) for c in there.checkpoints)
    assert [along(*c) for c in home.checkpoints] == sorted((along(*c) for c in home.checkpoints), reverse=True)


def test_the_path_is_the_most_common_track_and_a_detour_lowers_the_confidence():
    detour = driven(6, [(0, 1000), (10000, 0), (0, -1000)])
    result = learned([*straight(6), detour])

    [route] = result.routes
    assert route.trips_seen == 7
    assert route.confidence == round(6 / 7 * 1.0, 3)
    north = offset(ALPHA, north_m=1000)[0]
    assert all(abs(c[0] - ALPHA[0]) < abs(north - ALPHA[0]) / 10 for c in route.checkpoints)


def test_the_first_stage_zone_beside_the_path_beyond_the_origins_loops_is_the_first_checkpoint():
    stage = offset(ALPHA, east_m=1600, north_m=30)
    inside = offset(ALPHA, east_m=500, north_m=30)
    corners = [zone(str(uuid4()), "Corner", stage, False), zone(str(uuid4()), "Kona", inside, False)]
    layout = Layout.from_engine(
        3, [zone(A, "Alpha Stage", ALPHA, True), *corners, zone(B, "Bravo Terminus", BRAVO, True)], []
    )

    [route] = learned(straight(3), layout).routes

    assert route.checkpoints[0] == (round(stage[0], 6), round(stage[1], 6))
    assert all(along(*c) > LOOPS for c in route.checkpoints)


def test_a_short_route_keeps_the_checkpoints_that_fit_and_one_never_clear_of_the_termini_is_skipped():
    near = offset(ALPHA, east_m=2000)
    layout = Layout.from_engine(3, [zone(A, "Alpha Stage", ALPHA, True), zone(B, "Bravo Terminus", near, True)], [])
    [route] = learned([driven(d, [(2000, 0)]) for d in range(3)], layout).routes
    assert len(route.checkpoints) == 2
    assert all(along(*c) > LOOPS for c in route.checkpoints)

    touching = offset(ALPHA, east_m=250)
    layout = Layout.from_engine(3, [zone(A, "Alpha Stage", ALPHA, True), zone(B, "Bravo Terminus", touching, True)], [])
    result = learned([driven(d, [(250, 0)]) for d in range(3)], layout)
    assert (result.routes, result.skipped) == ((), 1)


@pytest.mark.parametrize("main", [True, False])
def test_an_end_name_another_zone_shares_of_any_kind_names_no_terminus(main):
    twin = Layout.from_engine(
        3,
        [
            zone(A, "Alpha Stage", ALPHA, True),
            zone(str(uuid4()), " alpha STAGE ", MID, main),
            zone(B, "Bravo Terminus", BRAVO, True),
        ],
        [],
    )
    assert learned(straight(3), twin).routes == ()


def test_an_end_names_a_terminus_trimmed_and_in_any_case_and_never_a_stage_or_the_other_end():
    [route] = learned(straight(3, ends=(" alpha STAGE ", "bravo terminus"))).routes
    assert (route.origin, route.destination) == (A, B)
    assert learned(straight(3, ends=("Mid", "Bravo Terminus"))).routes == ()
    assert learned(straight(3, ends=("Bravo Terminus", "Bravo Terminus"))).routes == ()


def test_days_are_operating_days_which_start_at_three_in_nairobi():
    late = [driven(0, [(10000, 0)]), driven(0, [(10000, 0)], hour=18), driven(2, [(10000, 0)])]
    assert [t.started_at.astimezone(NAIROBI).day for t, _ in late] == [20, 21, 22]

    assert learned(late).routes == ()
    [route] = learned([*late, driven(3, [(10000, 0)])]).routes
    assert route.days_seen == 3


def test_the_counts_are_over_every_trip_and_only_the_newest_are_sampled(monkeypatch):
    monkeypatch.setattr(route_learning, "SAMPLE", 2)
    trips = straight(3) + straight(2, vehicle=V2, hour=3)
    found = runs(LAYOUT, [t for t, _ in trips])

    [run] = found
    assert (len(run.trips), run.days, run.vehicles) == (5, 3, 2)
    assert [t.started_at for t in run.sample] == sorted((t.started_at for t, _ in trips), reverse=True)[:2]
    [route] = plan(LAYOUT, found, {t.id: fixes(p, CONFIG) for t, p in trips}, LOOPS).routes
    assert (route.trips_seen, route.days_seen, route.vehicles_seen) == (5, 3, 2)


def test_the_plan_is_the_same_whatever_order_the_trips_come_in():
    trips = straight(4) + back()
    shuffled = trips[:]
    random.Random(7).shuffle(shuffled)

    assert learned(trips).payload() == learned(shuffled).payload()


def test_at_most_the_limit_of_routes_are_kept_those_seen_on_the_most_days(monkeypatch):
    monkeypatch.setattr(route_learning, "MAX_ROUTES", 1)
    result = learned(straight(3) + back(4))

    assert ([(r.origin, r.destination) for r in result.routes], result.skipped) == ([(B, A)], 1)


def test_a_week_on_the_same_roads_sends_the_published_routes_so_the_database_publishes_nothing():
    before = learned(straight(7) + back(7))
    week = [driven(d, [(0, 20), (10000, 0), (0, -20)]) for d in range(1, 9)] + back(8)
    [afresh] = [r for r in learned(week).routes if r.origin == A]

    again = learned(week, Layout.from_engine(3, ZONES, published(*before.routes)))

    assert [stored(r) for r in again.routes] == [stored(r) for r in before.routes]
    [there] = [r for r in again.routes if r.origin == A]
    assert (there.trips_seen, there.days_seen) == (8, 8)
    assert afresh.checkpoints != there.checkpoints


@pytest.mark.parametrize(("metres", "kept"), [(40, True), (60, False)])
def test_published_checkpoints_are_kept_only_while_the_path_passes_within_the_keep_distance(metres, kept):
    [fresh] = learned(straight(4)).routes
    moved = replace(fresh, checkpoints=north(fresh, metres))

    [route] = learned(straight(4), Layout.from_engine(3, ZONES, published(moved))).routes

    assert route.checkpoints == (moved.checkpoints if kept else fresh.checkpoints)


def test_published_checkpoints_out_of_order_on_a_terminus_now_or_of_other_ends_are_learned_afresh():
    [fresh] = learned(straight(4)).routes
    backwards = replace(fresh, checkpoints=fresh.checkpoints[::-1])
    other_ends = replace(fresh, origin=B, destination=A, checkpoints=north(fresh, 40))
    layout = Layout.from_engine(3, ZONES, published(backwards, other_ends))
    assert learned(straight(4), layout).routes == (fresh,)

    covered = [*ZONES, zone(str(uuid4()), "Charlie", fresh.checkpoints[2], True)]
    [anew] = learned(straight(4), Layout.from_engine(3, covered, [])).routes
    [route] = learned(straight(4), Layout.from_engine(3, covered, published(fresh))).routes
    assert route.checkpoints == anew.checkpoints != fresh.checkpoints


@pytest.mark.parametrize("before", [0.95, 0.727, 0.429])
def test_a_kept_route_keeps_its_published_confidence_and_a_relearned_one_sends_the_new(before):
    [fresh] = learned(straight(7)).routes
    assert fresh.confidence == 1.0

    [kept] = learned(straight(7), Layout.from_engine(3, ZONES, published(replace(fresh, confidence=before)))).routes
    moved = replace(fresh, confidence=before, checkpoints=north(fresh, 400))
    [relearned] = learned(straight(7), Layout.from_engine(3, ZONES, published(moved))).routes

    assert (kept.confidence, kept.checkpoints) == (before, fresh.checkpoints)
    assert (relearned.confidence, relearned.checkpoints) == (1.0, fresh.checkpoints)


def test_the_payload_is_what_the_database_reads_and_the_engine_judges_a_new_run_by_it():
    [route] = learned(straight(3)).routes
    payload = route.payload()
    assert set(payload) == PAYLOAD_KEYS
    assert set(payload["checkpoints"][0]) == {"lat", "lon"}

    engine = Route.from_engine({"id": "r1", **payload}, NAMES)
    progress = Progress()
    _, positions = driven(9, [(10000, 0)])
    for p in positions:
        progress.see([engine], p.lat, p.lon, p.time, 100)
    verdict = progress.judge([engine], positions[-1].time, 0.8)
    assert (engine.origin, engine.destination) == ("Alpha Stage", "Bravo Terminus")
    assert (verdict.passed, verdict.total, verdict.reasons) == (len(route.checkpoints), len(route.checkpoints), ())


def test_a_learned_route_refuses_what_the_database_would():
    cps = ((0.0, 1.0), (0.0, 2.0))
    with pytest.raises(ValueError, match="route_invalid"):
        LearnedRoute(A, A, 0.5, 1, 1, 1, cps)
    with pytest.raises(ValueError, match="route_invalid"):
        LearnedRoute(A, B, 1.5, 1, 1, 1, cps)
    with pytest.raises(ValueError, match="route_invalid"):
        LearnedRoute(A, B, 0.5, 1, 1, 1, cps * 4 + cps[:1])
    with pytest.raises(ValueError, match="route_invalid"):
        LearnedRoute(A, B, 0.5, 1, 1, 1, ((0.0, 1.0), (90.5, 2.0)))
    assert len(LearnedRoute(A, B, 0.5, 1, 1, 1, cps * 4).checkpoints) == 8


def test_only_fixes_the_engine_would_accept_shape_a_track():
    t = T0
    pings = [
        Position(1, t, *ALPHA, 40, 9),
        Position(2, t + timedelta(seconds=5), *offset(ALPHA, east_m=50), 40, 9, quarantined=True),
        Position(3, t + timedelta(seconds=10), 0.0, 0.0, 40, 9),
        Position(4, t + timedelta(seconds=15), *offset(ALPHA, east_m=150), 40, 2),
        Position(5, t + timedelta(seconds=20), *offset(ALPHA, east_m=5000), 40, 9),
        Position(6, t + timedelta(seconds=25), *offset(ALPHA, east_m=250), 40, 9),
    ]

    assert fixes(reversed(pings), CONFIG) == (ALPHA, offset(ALPHA, east_m=250))


@pytest.mark.parametrize("config", [CONFIG, MachineConfig(min_sats=6, max_hdop=2.0)])
def test_the_learning_reads_exactly_the_fixes_the_machine_reads(config):
    rng = random.Random(11)
    noisy: list[Position] = []
    for i, p in enumerate(Track(here=ALPHA).dwell(60).drive(east_m=10000).dwell(60).positions):
        roll = rng.random()
        if roll < 0.05 or 40 <= i < 43:
            p = replace(p, lat=p.lat + 0.05)
        elif roll < 0.1:
            p = replace(p, quarantined=True)
        elif roll < 0.15:
            p = replace(p, lat=0.0, lon=0.0)
        elif roll < 0.2 and noisy:
            p = replace(p, time=noisy[-1].time)
        noisy.append(replace(p, sats=rng.randint(3, 9), hdop=rng.choice([None, 0.8, 1.5, 2.5, 4.0])))
    machine, read = TripMachine(config), []
    for p in noisy:
        machine.observe(p, zones())
        if machine.fixes.last is p:
            read.append((p.lat, p.lon))

    assert 0 < len(read) < len(noisy)
    assert fixes(reversed(noisy), config) == tuple(read)


class Side:
    def __init__(self, trips: list[tuple[LearningTrip, list[Position]]]):
        self.rows = sorted((t for t, _ in trips), key=lambda t: (t.started_at, t.id))
        self.by_vehicle: dict[UUID, list[Position]] = {}
        for t, p in trips:
            self.by_vehicle.setdefault(t.vehicle_id, []).extend(p)
        self.trip_calls: list[tuple] = []
        self.position_calls: list[tuple] = []

    async def trips(self, tenant, from_, to, after_started, after_id, limit):
        self.trip_calls.append((from_, to, after_started, after_id, limit))
        rows = [t for t in self.rows if from_ <= t.started_at < to]
        if after_started is not None:
            rows = [t for t in rows if (t.started_at, t.id) > (after_started, after_id)]
        return rows[:limit]

    async def positions(self, vehicle, after, until, limit):
        self.position_calls.append((vehicle, after, until))
        rows = sorted((p for p in self.by_vehicle[vehicle] if after < p.time < until), key=lambda p: p.time)
        return rows[:limit]


async def test_gather_pages_every_read_and_reads_only_sampled_trips_positions(monkeypatch):
    monkeypatch.setattr(route_learning, "TRIPS_PAGE", 2)
    monkeypatch.setattr(route_learning, "POSITIONS_PAGE", 40)
    monkeypatch.setattr(route_learning, "SAMPLE", 3)
    trips = straight(4)
    side = Side(trips)
    now = T0 + timedelta(days=5)

    found, tracks = await gather(side, uuid4(), LAYOUT, now, CONFIG)

    assert [c[2:] for c in side.trip_calls] == [
        (None, None, 2),
        (trips[1][0].started_at, trips[1][0].id, 2),
        (trips[3][0].started_at, trips[3][0].id, 2),
    ]
    assert side.trip_calls[0][:2] == (now - route_learning.WINDOW, now)
    [run] = found
    assert set(tracks) == {t.id for t in run.sample} == {t.id for t, _ in trips[1:]}
    for t, p in trips[1:]:
        assert tracks[t.id] == fixes(p, CONFIG)
    assert len(side.position_calls) > 3


def test_no_checkpoint_lies_within_the_engines_loop_radius_of_the_origin_terminus():
    [route] = learned(straight(3)).routes

    assert all(along(*c) > LOOPS for c in route.checkpoints)
    assert along(*route.checkpoints[0]) < LOOPS + route_learning.SPACING_M


@pytest.mark.parametrize("loop_max_m", [1500.0, 3000.0])
def test_the_clearance_is_the_radius_the_engine_config_carries_and_not_a_constant_of_its_own(loop_max_m):
    [route] = learned(straight(3), loop_max_m=loop_max_m).routes

    assert all(along(*c) > loop_max_m for c in route.checkpoints)
    assert any(along(*c) < loop_max_m + route_learning.SPACING_M for c in route.checkpoints)


@pytest.mark.parametrize("loops", [1, 2, 3, 4])
def test_a_loop_out_of_the_origin_and_back_never_passes_a_first_checkpoint_however_often_it_is_driven(loops):
    [route] = learned(straight(4)).routes
    engine = Route.from_engine({"id": "r1", **route.payload()}, NAMES)

    track = Track(at=T0 + timedelta(days=9), here=ALPHA)
    for _ in range(loops):
        track.drive(east_m=LOOPS - 300).dwell(60).drive(east_m=-(LOOPS - 300)).dwell(120)
    progress = Progress()
    for p in track.positions:
        progress.see([engine], p.lat, p.lon, p.time, CONFIG.checkpoint_radius_m)

    assert not progress.reached_first([engine])
    assert progress.empty


def test_a_loop_closed_as_a_trip_and_a_service_run_to_a_garage_feed_no_route():
    garage = str(uuid4())
    layout = Layout.from_engine(
        3, [*ZONES, zone(garage, "Kona Garage", offset(ALPHA, east_m=1200, north_m=400), False)], []
    )
    loops = [driven(d, [(1200, 0), (-1200, 0)], ends=("Alpha Stage", "Alpha Stage")) for d in range(4)]
    service = [driven(d, [(1200, 400)], ends=("Alpha Stage", "Kona Garage"), hour=4) for d in range(4)]

    assert learned(loops + service, layout).routes == ()

    result = learned(loops + service + straight(3), layout)
    [route] = result.routes
    assert (route.origin, route.destination, route.trips_seen) == (A, B, 3)


async def test_the_learning_reads_arrived_trips_alone_so_a_noise_run_never_reaches_it():
    real = straight(3)
    side = Side(real)

    found, tracks = await gather(side, uuid4(), LAYOUT, T0 + timedelta(days=5), CONFIG)

    assert [(r.origin, r.destination) for r in found] == [(A, B)]
    assert set(tracks) == {t.id for t, _ in real}
    assert [c[2:] for c in side.trip_calls] == [(None, None, route_learning.TRIPS_PAGE)]


def test_a_pair_whose_path_leaves_too_few_points_beyond_the_loops_publishes_no_route():
    near = offset(ALPHA, east_m=1300)
    layout = Layout.from_engine(3, [zone(A, "Alpha Stage", ALPHA, True), zone(B, "Bravo Terminus", near, True)], [])

    result = learned([driven(d, [(1300, 0)]) for d in range(3)], layout)

    assert (result.routes, result.skipped, result.payload()) == ((), 1, [])


def test_a_published_checkpoint_inside_the_loops_is_learned_afresh():
    [fresh] = learned(straight(4)).routes
    stale = replace(fresh, checkpoints=(offset(ALPHA, east_m=300), *fresh.checkpoints[1:]))

    [route] = learned(straight(4), Layout.from_engine(3, ZONES, published(stale))).routes

    assert route.checkpoints == fresh.checkpoints
    assert all(along(*c) > LOOPS for c in route.checkpoints)


def test_a_version_2_tenant_learns_the_checkpoints_it_learns_today_and_a_version_3_one_clears_the_loops():
    [v2] = learned(straight(4), loop_max_m=V2_LOOPS).routes
    [v3] = learned(straight(4), loop_max_m=LOOPS).routes

    assert V2_LOOPS == 0
    assert any(along(*c) <= LOOPS for c in v2.checkpoints)
    assert all(along(*c) > LOOPS for c in v3.checkpoints)
    assert v2.checkpoints != v3.checkpoints


def test_a_version_2_tenants_published_routes_still_pass_so_nothing_is_republished_on_deploy():
    before = learned(straight(7) + back(7), loop_max_m=V2_LOOPS)
    layout = Layout.from_engine(3, ZONES, published(*before.routes))

    again = learned(straight(7) + back(7), layout, loop_max_m=V2_LOOPS)

    assert [stored(r) for r in again.routes] == [stored(r) for r in before.routes]


def split(one_way: int = 3, days: int = 5) -> list[tuple[LearningTrip, list[Position]]]:
    """Runs on one road for 8 km that part 2 km short of the destination: `one_way` of them by the north, the rest by
    the south, as an evening run turns off into town."""
    return [
        driven(d, [(8000, 0), (0, 600 if d < one_way else -600), (2000, 0), (0, -600 if d < one_way else 600)])
        for d in range(days)
    ]


def on_the_shared_road(c: tuple[float, float]) -> bool:
    return abs(c[0] - ALPHA[0]) * METRES_PER_DEGREE <= route_learning.SHARED_M and along(*c) <= 8000 + 100


def test_runs_that_part_near_the_destination_get_checkpoints_only_where_nearly_all_of_them_pass(monkeypatch):
    [route] = learned(split()).routes
    assert len(route.checkpoints) >= 2
    assert all(on_the_shared_road(c) for c in route.checkpoints)

    monkeypatch.setattr(route_learning, "SHARED", 0)
    [anyhow] = learned(split()).routes
    assert not all(on_the_shared_road(c) for c in anyhow.checkpoints)


def test_a_published_checkpoint_on_a_road_only_some_runs_take_is_learned_afresh(monkeypatch):
    [fresh] = learned(split()).routes
    with monkeypatch.context() as m:
        m.setattr(route_learning, "SHARED", 0)
        [before] = learned(split()).routes
    assert before.checkpoints != fresh.checkpoints

    [route] = learned(split(), Layout.from_engine(3, ZONES, published(before))).routes

    assert route.checkpoints == fresh.checkpoints


@pytest.mark.parametrize(("together", "routes"), [(4, 1), (3, 0)])
def test_a_route_needs_a_road_four_in_five_runs_share_clear_of_the_termini(together, routes):
    apart = [driven(d, [(10000, 0)] if d < together else [(0, 1500), (10000, 0), (0, -1500)]) for d in range(5)]

    result = learned(apart)

    assert (len(result.routes), result.skipped) == (routes, 1 - routes)


def week(passing: int, around: float, days: int = 10) -> list[tuple[LearningTrip, list[Position]]]:
    """Runs on the straight road, of which all but `passing` take a parallel street 150 m to the north for the 600 m
    around `around` metres out, so they miss a checkpoint there."""
    detour = [(around - 300, 0), (0, 150), (600, 0), (0, -150), (10000 - around - 300, 0)]
    return [driven(d, [(10000, 0)] if d < passing else detour) for d in range(days)]


@pytest.mark.parametrize(("passing", "kept"), [(8, True), (7, True), (6, False)])
def test_a_published_checkpoint_stays_while_seven_in_ten_runs_pass_it_though_a_new_one_needs_eight(passing, kept):
    [before] = learned(straight(10)).routes
    runs = week(passing, along(*before.checkpoints[2]))
    [afresh] = learned(runs).routes

    [route] = learned(runs, Layout.from_engine(3, ZONES, published(before))).routes

    assert route.checkpoints == (before.checkpoints if kept else afresh.checkpoints)
    assert (afresh.checkpoints == before.checkpoints) is (passing >= 8)


def test_a_route_whose_share_wobbles_around_four_in_five_is_not_republished(monkeypatch):
    [first] = learned(straight(10)).routes
    around = along(*first.checkpoints[2])
    [before] = learned(week(8, around)).routes
    assert before.checkpoints == first.checkpoints

    def republished() -> int:
        now, moves = before, 0
        for passing in (8, 7, 8, 7, 9, 7):
            [route] = learned(week(passing, around), Layout.from_engine(3, ZONES, published(now))).routes
            moves += stored(route) != stored(now)
            now = route
        return moves

    assert republished() == 0
    monkeypatch.setattr(route_learning, "KEEP_SHARED", route_learning.SHARED)
    assert republished() == 1
