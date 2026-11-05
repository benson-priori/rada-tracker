import json
from dataclasses import replace

import pytest

from rada.trips.events import NoiseKind, StateReset
from rada.trips.machine import MachineConfig, State, TripMachine, run as run_v2
from rada.trips.outings import NoiseConfig, OutingMachine, cut, run
from rada.trips.routes import Checkpoint, Route
from rada.trips.trip import parse_time
from rada.trips.zones import Zone, ZoneKind, ZoneSet
from tests.trips.tracks import ALPHA, Track, offset, zones

A, B = "Alpha Stage", "Bravo Terminus"
GARAGE, WASH, PUMP = "Kariobangi Garage", "Shine Car Wash", "Gulf Energy Pump"
GARAGE_EAST_M, WASH_NORTH_M, PUMP_EAST_M = 400, 400, 800
"""All three sit inside `confirm_travel_m` of Alpha, so a vehicle reaching one has not yet shown it is on a run."""


def service_zones() -> ZoneSet:
    """Alpha, Mid and Bravo as every machine test has them, plus three service places. None of them is `main`, so
    version 2 sees open road where version 3 sees a garage, a car wash and a pump."""
    z = zones()
    places = (
        (GARAGE, offset(ALPHA, east_m=GARAGE_EAST_M), ZoneKind.GARAGE),
        (WASH, offset(ALPHA, north_m=WASH_NORTH_M), ZoneKind.CAR_WASH),
        (PUMP, offset(ALPHA, east_m=PUMP_EAST_M), ZoneKind.FUEL),
    )
    return replace(z, zones=(*z.zones, *(Zone(n, p[0], p[1], 120, False, k) for n, p, k in places)))


def route_to_bravo(*east_m: float) -> ZoneSet:
    """A learned route out of Alpha, its checkpoints on the road east, over the service places."""
    points = tuple(Checkpoint(*offset(ALPHA, east_m=e)) for e in east_m)
    return replace(service_zones(), routes=(Route("r1", A, B, points, 0.9),))


def outings(track: Track, zone_set: ZoneSet | None = None, config: NoiseConfig | None = None) -> OutingMachine:
    m = OutingMachine(config or NoiseConfig())
    for p in track.positions:
        m.observe(p, zone_set or zones())
    return m


def at_alpha() -> Track:
    return Track(here=ALPHA).dwell(60)


def loop(track: Track, east_m: float = 1200, back_s: float = 300) -> Track:
    """Out to `east_m` and back into Alpha, then a wait there before whatever comes next."""
    return track.drive(east_m=east_m).drive(east_m=-east_m).dwell(back_s)


def noise(m: OutingMachine) -> list[tuple[str, int, str | None]]:
    _, _, excursions = m.take()
    return [(x["kind"], x["loops"], x["zone"]) for x in excursions]


def day(m: OutingMachine) -> tuple[list[dict], list[tuple[str, int, str | None]]]:
    """Every trip and noise run the machine has, reported or still open: what a caller sees over a whole span."""
    trips, _, reported = m.take()
    closing, held = cut(m.to_state())
    return trips + closing, [(x["kind"], x["loops"], x["zone"]) for x in reported + held]


def runs(m: OutingMachine) -> list[tuple[str, int, str | None]]:
    return day(m)[1]


def test_a_run_back_to_its_origin_inside_the_loop_radius_is_a_loop_where_version_2_made_a_trip():
    track = loop(at_alpha())
    v2 = run_v2(None, track.positions, zones())
    assert [(t["reason"], t["status"]) for t in v2.trips] == [("returned_to_origin", "short")]
    assert v2.excursions == [], "version 2 counts the loop as a trip and records no noise"

    m = outings(track)
    assert noise(m) == [], "the loop is held open while another loop can still join it"
    trips, excursions = cut(m.to_state())
    assert trips == []
    assert [(x["kind"], x["loops"], x["zone"], x["returned_at"] is not None) for x in excursions] == [
        (NoiseKind.LOOP.value, 1, A, True)
    ]
    assert 2200 <= excursions[0]["distance_m"] <= 2600
    assert m.state is State.AT_TERMINUS and m.zone and m.zone.name == A


def test_a_run_back_to_its_origin_beyond_the_loop_radius_is_still_a_returned_to_origin_trip():
    m = outings(loop(at_alpha(), east_m=3000))
    trips, _, excursions = m.take()
    assert [t["reason"] for t in trips] == ["returned_to_origin"] and excursions == []


def test_a_loop_that_passes_a_learned_routes_first_checkpoint_is_still_a_loop():
    """The Globe roundabout case: the turn point sits on the way out of the CBD, so version 2 confirms the trip at
    its first checkpoint. Where the vehicle came back decides, not what it passed."""
    with_route = replace(zones(), routes=route_to_bravo(1000, 9000).routes)
    track = loop(at_alpha())

    assert [t["reason"] for t in run_v2(None, track.positions, with_route).trips] == ["returned_to_origin"]
    assert day(outings(track, with_route)) == ([], [(NoiseKind.LOOP.value, 1, A)])


def test_loops_from_the_same_zone_inside_the_merge_window_are_one_noise_run_counted_in_loops():
    track = at_alpha()
    for _ in range(3):
        track = loop(track)
    m = outings(track)
    assert noise(m) == [], "the loop is held open while another loop can still join it"

    trips, excursions = cut(m.to_state())
    assert trips == []
    assert [(x["kind"], x["loops"], x["zone"]) for x in excursions] == [(NoiseKind.LOOP.value, 3, A)]
    _, one = cut(outings(loop(at_alpha())).to_state())
    assert excursions[0]["distance_m"] == 3 * one[0]["distance_m"], "every loop's distance counts towards the one run"
    assert parse_time(excursions[0]["exited_at"]) < parse_time(excursions[0]["returned_at"])


def test_a_loop_after_the_merge_window_is_a_second_noise_run():
    m = outings(loop(loop(at_alpha()), back_s=1200))
    assert noise(m) == [(NoiseKind.LOOP.value, 2, A)], "both loops merged, then the long wait reported them"
    assert cut(m.to_state())[1] == []

    far_apart = outings(loop(loop(at_alpha(), back_s=1000)))
    assert runs(far_apart) == [(NoiseKind.LOOP.value, 1, A)] * 2, "too late to merge: two runs of one loop each"


def test_the_merge_window_is_measured_from_the_return_not_the_departure():
    inside = outings(loop(loop(at_alpha(), back_s=880)))
    assert runs(inside) == [(NoiseKind.LOOP.value, 2, A)]


def test_a_real_trip_after_a_loop_ends_the_loop_and_is_still_a_trip():
    m = outings(loop(at_alpha()).drive(east_m=10000).dwell(60))
    trips, _, excursions = m.take()
    assert [(t["status"], t["reason"], t["end_zone"]) for t in trips] == [("done", "arrived", B)]
    assert [(x["kind"], x["loops"]) for x in excursions] == [(NoiseKind.LOOP.value, 1)]


def test_a_loop_the_data_never_returns_from_is_reported_as_it_stands():
    trips, excursions = cut(run(None, at_alpha().drive(east_m=800).positions, zones()).state)
    assert trips == []
    assert [(x["kind"], x["loops"], x["returned_at"]) for x in excursions] == [(NoiseKind.LOOP.value, 1, None)]


def test_a_departure_that_stands_in_a_garage_is_one_garage_run_covering_the_way_there_and_back():
    m = outings(
        at_alpha().drive(east_m=GARAGE_EAST_M).dwell(4 * 3600).drive(east_m=-GARAGE_EAST_M).dwell(600),
        service_zones(),
    )
    trips, found = day(m)
    assert trips == [], "a day at the garage is not a trip"
    assert found == [(ZoneKind.GARAGE.value, 1, A)], "one visit is one noise run, not a run there and a run back"
    assert m.state is State.AT_TERMINUS and m.zone and m.zone.name == A


def test_version_2_reads_a_garage_inside_its_confirm_distance_as_a_departure_that_never_came_back():
    """Beyond that distance version 2 makes it a trip: `scenarios/test_service_visits.py` holds that baseline."""
    track = at_alpha().drive(east_m=GARAGE_EAST_M).dwell(4 * 3600).drive(east_m=-GARAGE_EAST_M).dwell(600)
    v2 = run_v2(None, track.positions, service_zones())
    assert v2.trips == []
    assert [(x["kind"], x["returned_at"]) for x in v2.excursions] == [(NoiseKind.LOOP.value, None)]


def test_a_car_wash_visit_is_told_from_a_garage_visit_by_the_place_not_by_the_stay():
    wash = outings(
        at_alpha().drive(north_m=WASH_NORTH_M).dwell(2400).drive(north_m=-WASH_NORTH_M).dwell(600), service_zones()
    )
    assert runs(wash) == [(ZoneKind.CAR_WASH.value, 1, A)]

    pump = outings(
        at_alpha().drive(east_m=PUMP_EAST_M).dwell(240).drive(east_m=-PUMP_EAST_M).dwell(600), service_zones()
    )
    assert runs(pump) == [(ZoneKind.FUEL.value, 1, A)]


def test_passing_a_service_place_without_standing_still_is_not_a_visit():
    through = outings(at_alpha().drive(east_m=10000).dwell(60), service_zones())
    trips, _, excursions = through.take()
    assert [(t["status"], t["end_zone"]) for t in trips] == [("done", B)] and excursions == []

    crawling = outings(
        at_alpha().drive(east_m=PUMP_EAST_M, kmh=6).drive(east_m=10000 - PUMP_EAST_M).dwell(60), service_zones()
    )
    assert [t["end_zone"] for t in crawling.take()[0]] == [B], "a jam outside a pump is not a refuelling"


def test_a_stop_at_a_pump_shorter_than_the_dwell_leaves_the_run_a_trip():
    m = outings(
        at_alpha().drive(east_m=PUMP_EAST_M).dwell(60).drive(east_m=9200).dwell(60),
        service_zones(),
        NoiseConfig(service_dwell_s=120),
    )
    trips, _, excursions = m.take()
    assert [(t["status"], t["end_zone"]) for t in trips] == [("done", B)] and excursions == []


def roadside_wash(zone_set: ZoneSet) -> ZoneSet:
    wash = Zone("Roadside Wash", *offset(ALPHA, east_m=3000), 120, False, ZoneKind.CAR_WASH)
    return replace(zone_set, zones=(*zone_set.zones, wash))


def stop_at_the_wash(stay_s: float) -> Track:
    return at_alpha().drive(east_m=3000).dwell(stay_s).drive(east_m=7000).dwell(60)


def test_a_trip_a_checkpoint_vouches_for_that_stops_at_a_car_wash_on_its_way_is_still_one_trip():
    """Guard on recall: once a route's checkpoint shows it is on a run, a service place on the road is a stop in it."""
    trips, found = day(outings(stop_at_the_wash(2400), roadside_wash(route_to_bravo(2000, 9000))))
    assert [(t["status"], t["reason"], t["end_zone"]) for t in trips] == [("done", "arrived", B)]
    assert found == []


def test_a_trip_only_distance_confirmed_that_stands_at_a_car_wash_is_a_visit():
    """No route is learned from this stage, so nothing but the place tells this run from a run to the car wash: the
    user's rule, a car wash visit is never a trip, wins over a stop on a run nothing vouches for."""
    trips, found = day(outings(stop_at_the_wash(2400), roadside_wash(service_zones())))
    assert trips == [] and found == [(ZoneKind.CAR_WASH.value, 1, A)]


def test_a_trip_only_distance_confirmed_that_stops_short_of_the_dwell_at_a_car_wash_goes_on():
    trips, found = day(outings(stop_at_the_wash(60), roadside_wash(service_zones()), NoiseConfig(service_dwell_s=120)))
    assert [t["end_zone"] for t in trips] == [B] and found == []


def test_a_run_out_of_a_service_place_that_passes_a_checkpoint_is_one_trip_from_the_terminus_and_no_noise():
    """Loading at Alpha, fuelling 800 m out, then running to Bravo is one trip Alpha to Bravo, and the fuel stop is
    inside it: the same minutes are not also a noise run."""
    route = route_to_bravo(3000, 9000)
    fuelled = at_alpha().drive(east_m=PUMP_EAST_M).dwell(240).drive(east_m=9200).dwell(60)
    trips, found = day(outings(fuelled, route))
    assert [(t["status"], t["start_zone"], t["end_zone"]) for t in trips] == [("done", A, B)]
    assert found == []

    straight, _ = day(outings(at_alpha().drive(east_m=10000).dwell(60), route))
    assert trips[0]["started_at"] == straight[0]["started_at"], "the trip starts where it left Alpha, not at the pump"
    assert trips[0]["distance_m"] == pytest.approx(straight[0]["distance_m"], abs=200), (
        "all but the way out of the pump"
    )
    assert trips[0]["duration_s"] >= straight[0]["duration_s"] + 240, "the stop is inside the trip"


def test_the_visit_a_run_out_of_it_takes_back_survives_the_state_between_batches():
    route = route_to_bravo(3000, 9000)
    track = at_alpha().drive(east_m=PUMP_EAST_M).dwell(240).drive(east_m=9200).dwell(60)
    positions = track.positions
    whole, _ = day(outings(track, route))
    split = next(i for i, p in enumerate(positions) if run(None, positions[: i + 1], route).state["held"])

    first = run(None, positions[: split + 1], route)
    assert first.state["left"] and first.trips == []
    later = run(json.loads(json.dumps(first.state)), positions[split + 1 :], route)
    assert later.reset is None and later.excursions == []
    assert [t["started_at"] for t in later.trips] == [whole[0]["started_at"]]


def test_a_run_out_of_a_service_place_never_confirms_on_distance_alone():
    """A positioning run - out of the garage to the first stage of the day - is noise however far it drives."""
    m = outings(
        at_alpha().drive(east_m=GARAGE_EAST_M).dwell(600).drive(east_m=9600).dwell(60),
        service_zones(),
    )
    trips, found = day(m)
    assert trips == [], "no route is learned from Alpha, so nothing out of the garage can confirm"
    assert found == [(ZoneKind.GARAGE.value, 1, A)]


def test_a_run_from_a_terminus_to_another_terminus_is_a_trip_exactly_as_version_2_makes_it():
    track = at_alpha().drive(east_m=10000).dwell(60)
    v2, v3 = run_v2(None, track.positions, service_zones()), run(None, track.positions, service_zones())
    keys = ("status", "reason", "start_zone", "end_zone", "via", "distance_m", "duration_s", "route_key")
    assert [{k: t[k] for k in keys} for t in v3.trips] == [{k: t[k] for k in keys} for t in v2.trips]
    assert v3.trips and v3.excursions == [] and v2.excursions == []
    assert (v3.engine_version, v2.engine_version) == (3, 2)


def test_a_held_noise_run_survives_the_state_and_merges_with_a_loop_in_a_later_batch():
    track = loop(loop(at_alpha()))
    half = len(track.positions) // 2
    first, second = track.positions[:half], track.positions[half:]

    batch = run(None, first, zones())
    carried = json.loads(json.dumps(batch.state))
    later = run(carried, second, zones(), None, (batch.cursor_time, batch.cursor_seq))
    trips, excursions = cut(later.state)

    assert trips == [] and batch.trips == [] and later.trips == []
    reported = batch.excursions + later.excursions + excursions
    assert [(x["kind"], x["loops"]) for x in reported] == [(NoiseKind.LOOP.value, 2)], "merged across the batches"


def test_version_3_starts_fresh_on_a_version_2_state_so_a_switched_tenant_is_never_misread():
    v2_state = run_v2(None, at_alpha().drive(east_m=3000).positions, zones()).state
    batch = run(v2_state, at_alpha().positions, zones())
    assert batch.reset is StateReset.UNKNOWN_SCHEMA and batch.state["schema"] == 3

    v3_state = run(None, at_alpha().drive(east_m=3000).positions, zones()).state
    assert run_v2(v3_state, at_alpha().positions, zones()).reset is StateReset.UNKNOWN_SCHEMA


def test_a_state_whose_held_run_cannot_be_read_starts_the_machine_fresh():
    state = run(None, loop(at_alpha()).positions, zones()).state
    assert state["held"] and state["held_until"]
    assert run(state | {"held": None}, at_alpha().positions, zones()).reset is StateReset.STATE_INVALID
    assert run(state | {"service_out": "fuel", "from_zone": None}, at_alpha().positions, zones()).reset is (
        StateReset.STATE_INVALID
    )
    at_the_pump = run(None, at_alpha().drive(east_m=PUMP_EAST_M).dwell(240).positions, service_zones()).state
    assert run(at_the_pump | {"left": None}, at_alpha().positions, zones()).reset is StateReset.STATE_INVALID


def test_version_2_still_records_one_shape_of_excursion_with_the_loop_kind():
    m = TripMachine(MachineConfig())
    for p in at_alpha().drive(east_m=400).drive(east_m=-400).dwell(60).positions:
        m.observe(p, zones())
    _, _, excursions = m.take()
    assert [(x["kind"], x["loops"], x["zone"]) for x in excursions] == [(NoiseKind.LOOP.value, 1, A)]
    assert sorted(excursions[0]) == ["distance_m", "exited_at", "kind", "loops", "returned_at", "zone"]


def test_the_loop_thresholds_are_settings_and_version_2_decides_nothing_by_them():
    assert MachineConfig().loop_max_m == 0, "a version 2 tenant's route learning is untouched by this release"
    assert (NoiseConfig().loop_max_m, NoiseConfig().loop_merge_s, NoiseConfig().service_dwell_s) == (1500, 900, 120)

    tight = outings(loop(at_alpha()), config=NoiseConfig(loop_max_m=800))
    trips, _, excursions = tight.take()
    assert [t["reason"] for t in trips] == ["returned_to_origin"] and excursions == []


def test_a_zone_takes_its_kind_from_main_until_one_is_published_and_refuses_an_unknown_kind():
    assert Zone("Stage", ALPHA[0], ALPHA[1], 100, True).kind == ZoneKind.TERMINUS
    assert Zone("Park", ALPHA[0], ALPHA[1], 100, False).kind == ZoneKind.STAGE
    assert Zone("Pump", ALPHA[0], ALPHA[1], 100, False, ZoneKind.FUEL).service
    assert not Zone("Night", ALPHA[0], ALPHA[1], 100, False, ZoneKind.NIGHT).service
    with pytest.raises(ValueError, match="fuel_station"):
        Zone("Pump", ALPHA[0], ALPHA[1], 100, False, "fuel_station")


def test_a_zones_kind_comes_back_through_the_engine_row_and_the_machine_state():
    row = {"id": "1", "name": PUMP, "lat": ALPHA[0], "lon": ALPHA[1], "radius_m": 120, "main": False, "kind": "fuel"}
    published = ZoneSet.from_engine_row(4, [row])
    assert published.kind_of(PUMP) == ZoneKind.FUEL and published.serves(PUMP)
    assert not published.serves("no such zone")
    assert ZoneSet.from_engine_row(4, [row | {"kind": None}]).kind_of(PUMP) == ZoneKind.STAGE

    carried = json.loads(json.dumps(run(None, at_alpha().positions, service_zones()).state))
    assert carried["zone"]["kind"] == ZoneKind.TERMINUS
    assert run(carried, at_alpha().drive(east_m=400).dwell(600).positions, service_zones()).reset is None


def test_a_batch_fills_on_the_noise_runs_it_holds_as_version_2_fills_on_excursions():
    track = at_alpha()
    for _ in range(4):
        track = loop(track, back_s=1200)
    batch = run(None, track.positions, zones(), NoiseConfig(loop_merge_s=1))
    assert [(x["kind"], x["loops"]) for x in batch.excursions] == [(NoiseKind.LOOP.value, 1)] * 4
    assert batch.trips == []
