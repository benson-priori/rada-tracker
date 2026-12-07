"""A matatu that drops its last passengers just outside a terminus's circle and turns back: version 3 with `edge_m`
set reads a stand-still in the band round the circle, followed by a run back the way it came, as arriving there. A
queue at the edge that then enters the circle, and traffic that stands there and carries on, are what they were."""

from datetime import datetime, timedelta

from rada.trips.engine import Batch
from rada.trips.engines import TripEngine
from rada.trips.events import CloseReason, NoiseKind
from rada.trips.machine import MachineConfig
from rada.trips.trip import parse_time
from tests.trips.scenarios.cbd import Outcome, stage_zones, through, v3
from tests.trips.tracks import Track

TIMEOUT_S = MachineConfig().timeout_fallback_s
DAGORETTI = "Dagoretti Terminus"
SHORT_OF_IT_M = 9820
"""Dagoretti Terminus is 10 km east of the CBD stage with a 120 m circle, so this stands 180 m out, in the band."""
CBD = "CBD Stage"
HOME_BAND_M = 180
"""The CBD stage's circle is 120 m too, so this is in the band round it."""
KMH = 50


def edge(edge_m: float = 150, arrive_min_stay_s: float = 60) -> TripEngine:
    return v3(park_radius_m=4000, edge_m=edge_m, arrive_min_stay_s=arrive_min_stay_s, arrive_stay_m=50)


def stood_short() -> Track:
    """Out of the CBD stage and standing three minutes just short of Dagoretti Terminus."""
    return Track().dwell(300).drive(east_m=SHORT_OF_IT_M, kmh=50).dwell(180)


def turned_back() -> Track:
    return stood_short().drive(east_m=-2000, kmh=50).dwell(TIMEOUT_S + 1800, step_s=60)


def test_a_stand_at_the_edge_then_back_the_way_it_came_arrived_there():
    track = turned_back()
    out = through(edge(), track.positions, stage_zones())
    [trip] = out.trips
    assert (trip["end_zone"], trip["reason"]) == (DAGORETTI, CloseReason.ARRIVED.value)
    stand = track.positions[0].time + timedelta(seconds=300 + SHORT_OF_IT_M / (50 / 3.6))
    assert parse_time(trip["ended_at"]) < stand, "it arrived on reaching the edge, before it stood"
    [run] = out.noise
    assert (run["kind"], run["zone"]) == (NoiseKind.POSITIONING.value, DAGORETTI), "then a yard move"
    assert parse_time(run["exited_at"]) >= stand + timedelta(seconds=170), "it left where it last stood"


def test_with_the_edge_off_the_same_run_is_one_trip_to_the_park():
    track = turned_back()
    for off in (edge(edge_m=0), edge(arrive_min_stay_s=0)):
        out = through(off, track.positions, stage_zones())
        assert [(t["end_zone"], t["reason"]) for t in out.trips] == [(None, CloseReason.TIMEOUT.value)]
        assert "edge" not in edge(edge_m=0).run(None, track.positions, stage_zones()).state


def test_a_queue_at_the_edge_that_then_enters_arrives_where_the_circle_says():
    track = stood_short().drive(east_m=180, kmh=20).dwell(600)
    on, off = through(edge(), track.positions, stage_zones()), through(edge(edge_m=0), track.positions, stage_zones())
    assert on == off
    assert [t["end_zone"] for t in on.trips] == [DAGORETTI]


def test_traffic_that_stands_at_the_edge_and_carries_on_is_not_an_arrival():
    track = Track().dwell(300).drive(north_m=200, kmh=30).drive(east_m=10000, kmh=50).dwell(180)
    track.drive(east_m=3000, kmh=50).dwell(600)
    on, off = through(edge(), track.positions, stage_zones()), through(edge(edge_m=0), track.positions, stage_zones())
    assert on == off
    assert DAGORETTI not in [t["end_zone"] for t in on.trips]


def test_a_vehicle_still_standing_at_the_edge_when_the_fallback_fires_arrived_there():
    track = stood_short().dwell(TIMEOUT_S + 1800, step_s=60)
    [trip] = through(edge(), track.positions, stage_zones()).trips
    assert (trip["end_zone"], trip["reason"]) == (DAGORETTI, CloseReason.ARRIVED.value)


def in_two_batches(track: Track, at: datetime) -> tuple[Batch, Outcome]:
    """`track` run in two batches cut at `at`: the first batch, and what the two together closed and recorded."""
    cut_at = next(i for i, p in enumerate(track.positions) if p.time > at)
    first = edge().run(None, track.positions[:cut_at], stage_zones())
    engine = edge()
    second = engine.run(first.state, track.positions[cut_at:], stage_zones())
    closed, still_out = engine.cut(second.state)
    trips = [t for t in first.trips + second.trips if t["status"] != "live"] + closed
    return first, Outcome(
        sorted(trips, key=lambda t: t["started_at"]), first.excursions + second.excursions + still_out
    )


def test_a_stand_at_the_edge_survives_a_batch_boundary():
    track = turned_back()
    mid_stand = track.positions[0].time + timedelta(seconds=300 + SHORT_OF_IT_M / (50 / 3.6) + 90)
    first, split = in_two_batches(track, mid_stand)
    assert first.state["edge"]["zone"]["name"] == DAGORETTI
    assert split == through(edge(), track.positions, stage_zones())


def turned_short(stand_s: float, back_m: float = 2000) -> Track:
    """Into the band short of Dagoretti Terminus, standing `stand_s` (less than the stay), back `back_m` the way it
    came and parked there past the timeout."""
    track = Track().dwell(300).drive(east_m=SHORT_OF_IT_M, kmh=50)
    if stand_s:
        track.dwell(stand_s)
    return track.drive(east_m=-back_m, kmh=50).dwell(TIMEOUT_S + 1800, step_s=60)


def test_a_turn_in_the_band_short_of_the_stay_then_a_park_near_it_arrived_on_reaching_the_band():
    for stand_s in (0, 30):
        track = turned_short(stand_s)
        out = through(edge(), track.positions, stage_zones())
        [trip] = out.trips
        assert (trip["end_zone"], trip["reason"]) == (DAGORETTI, CloseReason.ARRIVED.value), stand_s
        reached = track.positions[0].time + timedelta(seconds=300 + SHORT_OF_IT_M / (50 / 3.6))
        assert parse_time(trip["ended_at"]) < reached, "it arrived on reaching the band, before its farthest point"
        [run] = out.noise
        assert (run["kind"], run["zone"]) == (NoiseKind.POSITIONING.value, DAGORETTI), "then a yard move to the park"
        off = through(edge(edge_m=0), track.positions, stage_zones())
        assert [(t["end_zone"], t["reason"]) for t in off.trips] == [(None, CloseReason.TIMEOUT.value)]


def test_a_turn_in_the_band_that_then_went_beyond_the_park_radius_times_out_at_the_park():
    track = Track().dwell(300).drive(east_m=SHORT_OF_IT_M, kmh=50).drive(east_m=-5000, kmh=50)
    track.drive(east_m=3000, kmh=50).dwell(TIMEOUT_S + 1800, step_s=60)
    out = through(edge(), track.positions, stage_zones())
    assert out.noise == [], "it parked 2 km from the terminus, but had gone 5 km from it"
    assert [(t["end_zone"], t["reason"]) for t in out.trips] == [(None, CloseReason.TIMEOUT.value)]


def test_the_band_on_the_way_out_of_a_circle_driven_through_keeps_the_entry_of_the_circle():
    track = Track().dwell(300).drive(east_m=12500, kmh=50).dwell(TIMEOUT_S + 1800, step_s=60)
    on, off = through(edge(), track.positions, stage_zones()), through(edge(edge_m=0), track.positions, stage_zones())
    assert on == off
    assert [(t["end_zone"], t["reason"]) for t in on.trips] == [(DAGORETTI, CloseReason.ARRIVED.value)]


def test_the_band_passed_survives_a_batch_boundary():
    track = turned_short(30)
    at = track.positions[0].time + timedelta(hours=1)
    first, split = in_two_batches(track, at)
    assert first.state["skirted"]["zone"]["name"] == DAGORETTI
    before = [p for p in track.positions if p.time <= at]
    assert "skirted" not in edge(edge_m=0).run(None, before, stage_zones()).state
    assert split == through(edge(), track.positions, stage_zones())


def came_home(out_m: float, stand_s: float) -> Track:
    """Out of the CBD stage `out_m` east and back into the band round its circle, standing there `stand_s`."""
    track = Track().dwell(300).drive(east_m=out_m, kmh=KMH).drive(east_m=HOME_BAND_M - out_m, kmh=KMH)
    return track.dwell(stand_s) if stand_s else track


def stood_at_home(out_m: float = 5000) -> Track:
    """Back from `out_m` to stand the stay in the CBD stage's band, then on to Dagoretti Terminus without entering."""
    return came_home(out_m, 180).drive(east_m=10000 - HOME_BAND_M, kmh=KMH).dwell(600)


def home_at(out_m: float) -> float:
    """Seconds from the start of `came_home(out_m, ...)` to its stand in the band."""
    return 300 + (2 * out_m - HOME_BAND_M) / (KMH / 3.6)


def test_back_in_its_own_band_short_of_the_stay_then_parked_near_it_returned_on_reaching_the_band():
    track = came_home(5000, 30).drive(east_m=2000, kmh=KMH).dwell(TIMEOUT_S + 1800, step_s=60)
    out = through(edge(), track.positions, stage_zones())
    [trip] = out.trips
    assert (trip["end_zone"], trip["reason"]) == (CBD, CloseReason.RETURNED_TO_ORIGIN.value)
    assert parse_time(trip["ended_at"]) < track.positions[0].time + timedelta(seconds=home_at(5000))
    [run] = out.noise
    assert (run["kind"], run["zone"]) == (NoiseKind.POSITIONING.value, CBD), "then a yard move to the park"
    off = through(edge(edge_m=0), track.positions, stage_zones())
    assert [(t["end_zone"], t["reason"]) for t in off.trips] == [(None, CloseReason.TIMEOUT.value)]


def test_a_stay_in_its_own_band_then_away_returned_there_and_departed_again():
    track = stood_at_home()
    out = through(edge(), track.positions, stage_zones())
    assert [(t["end_zone"], t["reason"]) for t in out.trips] == [
        (CBD, CloseReason.RETURNED_TO_ORIGIN.value),
        (DAGORETTI, CloseReason.ARRIVED.value),
    ]
    assert parse_time(out.trips[0]["ended_at"]) < track.positions[0].time + timedelta(seconds=home_at(5000))
    assert parse_time(out.trips[1]["started_at"]) >= track.positions[0].time + timedelta(seconds=home_at(5000) + 170)
    off = through(edge(edge_m=0), track.positions, stage_zones())
    assert [t["end_zone"] for t in off.trips] == [DAGORETTI]


def test_a_stand_in_its_own_band_within_a_holding_loop_is_not_a_return():
    track = stood_at_home(out_m=1000)
    on, off = through(edge(), track.positions, stage_zones()), through(edge(edge_m=0), track.positions, stage_zones())
    assert on == off
    assert [t["end_zone"] for t in on.trips] == [DAGORETTI]
    first, _ = in_two_batches(track, track.positions[0].time + timedelta(seconds=home_at(1000) + 90))
    assert first.state["edge"] is None, "its own band is not watched while the run could still be a holding loop"


def test_a_stand_in_its_own_band_survives_a_batch_boundary():
    track = stood_at_home()
    first, split = in_two_batches(track, track.positions[0].time + timedelta(seconds=home_at(5000) + 90))
    assert first.state["edge"]["zone"]["name"] == CBD
    assert split == through(edge(), track.positions, stage_zones())
