"""A vehicle that turns for home inside a terminus arrived there, though it never stood for the stay: the farthest its
run got from the origin was inside the terminus, and it leaves nearer the origin. Through traffic, a jam crawl and a
return leg that passes the terminus still pass through. The roundabout tracks copy the shape of the Waiyaki Way
vehicles at Kahawa Railways Roundabout on 2026-12-01 to 12-03: in from the west-northwest, a stand of about 35 s near
the centre, round the far side and out by another road toward town. Every track here is synthetic."""

import json

import pytest

from rada.trips.events import CloseReason
from rada.trips.machine import STATE_SCHEMA, MachineConfig, run
from rada.trips.zones import ZoneSet
from tests.trips.scenarios.cbd import through, v3
from tests.trips.tracks import ALPHA, Track, zones

ALPHA_STAGE, BRAVO = "Alpha Stage", "Bravo Terminus"
STAY = MachineConfig(arrive_min_stay_s=60, arrive_stay_m=50)
"""The minute and 50 m the rules proposal asks."""
OFF = MachineConfig()


def termini() -> ZoneSet:
    """Alpha, and Bravo 10 km east of it with a 150 m circle, as Kahawa's."""
    return zones(radius_m=150)


def closed(trips: list[dict]) -> list[dict]:
    return [t for t in trips if t["status"] != "live"]


def today(track: Track) -> list[dict]:
    """What arriving on entry makes of `track`."""
    return closed(run(None, track.positions, termini(), OFF).trips)


def legs(trips: list[dict]) -> list[tuple[str | None, str | None, str]]:
    return [(t["start_zone"], t["end_zone"], t["reason"]) for t in trips]


def to_the_roundabout(stand_s: int = 35) -> Track:
    """Out of Alpha, onto Bravo's road 300 m short of it on the north-west side, and in at 20 km/h to stand at the
    centre."""
    track = Track(here=ALPHA).dwell(60).drive(east_m=9700, north_m=150)
    return track.drive(east_m=300, north_m=-150, kmh=20).dwell(stand_s)


def round_and_home(track: Track) -> Track:
    """Round the far side of the roundabout, out south-west by another road and home to Alpha, standing there."""
    track.drive(east_m=110, kmh=12).drive(north_m=-40, kmh=12).drive(east_m=-45, north_m=-100, kmh=15)
    return track.drive(east_m=-400, north_m=-400, kmh=30).drive(east_m=-9665, north_m=540).dwell(120)


def stored(state: dict) -> dict:
    return json.loads(json.dumps(state))


def test_rounding_the_roundabout_back_toward_town_arrived_at_the_entry_without_the_stay():
    track = round_and_home(to_the_roundabout())
    trips = closed(run(None, track.positions, termini(), STAY).trips)
    assert legs(trips) == [(ALPHA_STAGE, BRAVO, "arrived"), (BRAVO, ALPHA_STAGE, "arrived")]
    assert trips == today(track), "closed at the entry with the figures it had then, then a departure at the exit"


def test_a_u_turn_with_no_stop_at_all_arrived():
    track = Track(here=ALPHA).dwell(60).drive(east_m=10000).drive(north_m=-15, kmh=10)
    track.drive(east_m=-10000).dwell(120)
    trips = closed(run(None, track.positions, termini(), STAY).trips)
    assert legs(trips) == [(ALPHA_STAGE, BRAVO, "arrived"), (BRAVO, ALPHA_STAGE, "arrived")]
    assert trips == today(track)


@pytest.mark.parametrize(
    ("east_m", "north_m"), [(3000, 0), (0, 3000), (0, -3000), (2000, -2000)], ids=["on", "left", "right", "away"]
)
def test_standing_short_of_the_stay_then_carrying_on_away_from_home_passes(east_m, north_m):
    track = to_the_roundabout().drive(east_m=east_m, north_m=north_m)
    batch = run(None, track.positions, termini(), STAY)
    assert closed(batch.trips) == []
    [live] = batch.trips
    assert (live["status"], live["start_zone"], live["via"][-1]) == ("live", ALPHA_STAGE, BRAVO)


def test_a_jam_crawl_that_jitters_back_through_the_terminus_passes():
    track = Track(here=ALPHA).dwell(60).drive(east_m=9800)
    for _ in range(8):
        track.drive(east_m=40, kmh=6).glitch(east_m=-30, speed=4)
    track.drive(east_m=3000)
    batch = run(None, track.positions, termini(), STAY)
    assert closed(batch.trips) == [] and batch.trips[0]["via"][-1] == BRAVO


def test_a_return_leg_that_passes_the_terminus_without_stopping_passes_it_and_ends_at_the_origin():
    track = Track(here=ALPHA).dwell(60).drive(east_m=12000).drive(north_m=-15, kmh=10).drive(east_m=-12000)
    track.dwell(120)
    [trip] = closed(run(None, track.positions, termini(), STAY).trips)
    assert (trip["start_zone"], trip["end_zone"], trip["reason"]) == (
        ALPHA_STAGE,
        ALPHA_STAGE,
        CloseReason.RETURNED_TO_ORIGIN.value,
    )
    assert BRAVO in trip["via"], "the far point was 2 km past Bravo, so Bravo is not where the run turned"


def test_running_along_the_edge_out_on_the_home_side_and_back_in_to_park_arrives_on_the_stay():
    """The vehicles at Ngong Bus Terminus: heading away from home, in across the south edge, then along it toward home
    and a few metres out of the circle, and back in to park. The farthest point is where it first touched the circle,
    so it never turned inside."""
    track = Track(here=ALPHA).dwell(60).drive(east_m=9750, north_m=-400).drive(east_m=210, north_m=275, kmh=20)
    track.drive(east_m=-80, kmh=15).drive(north_m=125, kmh=15).drive(east_m=120, kmh=15).dwell(90)
    [first_touch] = today(track)[:1]
    [trip] = closed(run(None, track.positions, termini(), STAY).trips)
    assert (trip["end_zone"], trip["reason"]) == (BRAVO, "arrived")
    assert trip["ended_at"] > first_touch["ended_at"], "it arrived where it came back in, as the stay says"

    proposal = v3(arrive_min_stay_s=60, arrive_stay_m=50, park_radius_m=4000, edge_m=150)
    out = through(proposal, track.positions, termini())
    assert legs(out.trips) == [(ALPHA_STAGE, BRAVO, "arrived")] and out.noise == [], "no loop out of the edge"


def test_a_stay_still_arrives_and_the_turn_after_it_is_the_departure():
    track = round_and_home(to_the_roundabout(stand_s=90))
    trips = closed(run(None, track.positions, termini(), STAY).trips)
    assert legs(trips) == [(ALPHA_STAGE, BRAVO, "arrived"), (BRAVO, ALPHA_STAGE, "arrived")]
    assert trips == today(track)


def test_engine_3_on_the_rules_proposal_reads_the_turn_the_same_way():
    proposal = v3(arrive_min_stay_s=60, arrive_stay_m=50, park_radius_m=4000, edge_m=150)
    track = round_and_home(to_the_roundabout())
    out = through(proposal, track.positions, termini())
    assert legs(out.trips) == [(ALPHA_STAGE, BRAVO, "arrived"), (BRAVO, ALPHA_STAGE, "arrived")]
    assert out.noise == []
    assert out.trips == through(v3(), track.positions, termini()).trips


def test_a_machine_stopped_at_any_fix_of_the_visit_and_restored_ends_the_same():
    track = to_the_roundabout()
    visit = len(track.positions) - 20
    positions = round_and_home(track).positions
    whole = run(None, positions, termini(), STAY)
    for k in range(visit, visit + 45):
        first = run(None, positions[:k], termini(), STAY)
        rest = run(stored(first.state), positions[k:], termini(), STAY, (first.cursor_time, first.cursor_seq))
        assert rest.reset is None, k
        assert closed(first.trips) + rest.trips == whole.trips, k
        assert first.events + rest.events == whole.events, k
        assert rest.state == whole.state, k


def test_a_pending_arrival_saved_before_the_turn_counted_passes_through_as_it_did():
    track = to_the_roundabout()
    first = run(None, track.positions, termini(), STAY)
    state = stored(first.state)
    assert state["schema"] == STATE_SCHEMA and state["pending"]["entry"]["zone"]["name"] == BRAVO
    del state["pending"]["entry"]
    start = len(track.positions)
    positions = round_and_home(track).positions[start:]

    rest = run(state, positions, termini(), STAY, (first.cursor_time, first.cursor_seq))
    assert rest.reset is None
    [trip] = closed(rest.trips)
    assert (trip["start_zone"], trip["end_zone"], trip["reason"]) == (
        ALPHA_STAGE,
        ALPHA_STAGE,
        CloseReason.RETURNED_TO_ORIGIN.value,
    )
    assert BRAVO in trip["via"]
