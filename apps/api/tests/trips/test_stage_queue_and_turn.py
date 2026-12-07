"""Two ways a matatu arrives at a stage that proposal 3's five-minute stay missed. At a busy stage it queues, creeping
a few metres up and back at a time, so it never stands 5 minutes within 50 m, yet it was there 5 minutes and drove
far more than the ground it gained: that queue is a stay. And at a stage where the road home leaves sideways or the
vehicle turns round the block, it stood a minute or two, left, and turned for home a few hundred metres on, outside
the circle: that arrived at the stage. A vehicle that crawls straight through, or drops off and drives on, still
passes. Every track here is synthetic."""

import json

import pytest

from rada.trips.events import CloseReason
from rada.trips.machine import Stay
from rada.trips.outings import NoiseConfig, run
from rada.trips.zones import Zone, ZoneKind, ZoneSet
from tests.trips.scenarios.cbd import LOOP_MAX_M, LOOP_MERGE_S, Outcome, through, v3
from tests.trips.tracks import ALPHA, Track, offset

HOME, STAGE, TOWN = "Home Terminus", "Busy Stage", "Town Terminus"
STAGE_N, TOWN_N, RADIUS = 8000, 12000, 150
PROPOSAL_3 = {
    "arrive_min_stay_s": 60,
    "arrive_stay_m": 50,
    "stage_min_stay_s": 300,
    "stage_hop_m": 3000,
    "park_radius_m": 4000,
    "edge_m": 150,
    "stage_queue_ratio": 1.5,
    "stage_turn_m": 1500,
}
ARRIVED = CloseReason.ARRIVED.value
WENT_HOME = [(HOME, HOME, CloseReason.RETURNED_TO_ORIGIN.value)]
"""A run that passed the stage and came back: one trip that returned to where it started."""


def zone(name: str, north_m: float, kind: ZoneKind) -> Zone:
    lat, lon = offset(ALPHA, north_m=north_m)
    return Zone(name, lat, lon, RADIUS, True, kind.value)


ZONES = ZoneSet(
    1, (zone(HOME, 0, ZoneKind.TERMINUS), zone(STAGE, STAGE_N, ZoneKind.STAGE), zone(TOWN, TOWN_N, ZoneKind.TERMINUS))
)


def replay(track: Track, **changed: float) -> Outcome:
    return through(v3(**(PROPOSAL_3 | changed)), track.positions, ZONES)


def legs(outcome: Outcome) -> list[tuple[str | None, str | None, str]]:
    return [(t["start_zone"], t["end_zone"], t["reason"]) for t in outcome.trips]


def from_home() -> Track:
    return Track(here=ALPHA).dwell(120)


def queued(track: Track, cycles: int = 9) -> Track:
    """Up the queue 30 m and back 15 m, standing 15 s after each: about 55 s a cycle, never 5 minutes within 50 m."""
    for _ in range(cycles):
        track.drive(north_m=30, kmh=10).dwell(15).drive(north_m=-15, kmh=10).dwell(15)
    return track


def on_to_town(track: Track) -> Track:
    lat, _ = track.here
    gained = (lat - ALPHA[0]) * 111194.93
    return track.drive(north_m=TOWN_N - gained, kmh=40).dwell(400)


def home_from(track: Track) -> Track:
    """Back to home, south and then west or east onto its line, and standing there."""
    lat, lon = track.here
    east = (lon - ALPHA[1]) * 111194.93 * 0.99975
    north = (lat - ALPHA[0]) * 111194.93
    return track.drive(north_m=-north, kmh=50).drive(east_m=-east, kmh=30).dwell(400)


def stood_at_stage(seconds: float = 120) -> Track:
    return from_home().drive(north_m=STAGE_N, kmh=50).dwell(seconds)


def sideways() -> Track:
    return home_from(stood_at_stage(120).drive(east_m=900, kmh=30))


def test_a_queue_that_creeps_up_and_back_for_the_stage_stay_arrives():
    outcome = replay(on_to_town(queued(from_home().drive(north_m=STAGE_N - 100, kmh=50))))
    assert legs(outcome) == [(HOME, STAGE, ARRIVED), (STAGE, TOWN, ARRIVED)]


def test_with_no_queue_ratio_the_same_queue_passes_on_to_town():
    outcome = replay(on_to_town(queued(from_home().drive(north_m=STAGE_N - 100, kmh=50))), stage_queue_ratio=0)
    assert legs(outcome) == [(HOME, TOWN, ARRIVED)]


def test_a_slow_crawl_straight_through_the_stage_passes():
    """3 km/h through the 300 m circle is six minutes inside it, all of it ground gained."""
    outcome = replay(on_to_town(from_home().drive(north_m=STAGE_N - 200, kmh=50).drive(north_m=400, kmh=3)))
    assert legs(outcome) == [(HOME, TOWN, ARRIVED)]


def test_a_drop_at_the_stage_and_on_to_town_is_one_trip():
    outcome = replay(on_to_town(stood_at_stage(120)))
    assert legs(outcome) == [(HOME, TOWN, ARRIVED)]


def test_a_stand_then_a_road_that_leaves_sideways_and_turns_for_home_arrives_at_the_stage():
    outcome = replay(sideways())
    assert legs(outcome) == [(HOME, STAGE, ARRIVED), (STAGE, HOME, ARRIVED)]


def test_with_no_turn_distance_the_sideways_exit_passes_the_stage():
    outcome = replay(sideways(), stage_turn_m=0)
    assert legs(outcome) == WENT_HOME


def test_a_u_turn_300_m_past_the_stage_after_standing_there_arrives():
    outcome = replay(home_from(stood_at_stage(120).drive(north_m=RADIUS + 300, kmh=30)))
    assert legs(outcome) == [(HOME, STAGE, ARRIVED), (STAGE, HOME, ARRIVED)]


def test_the_same_u_turn_after_driving_through_without_standing_passes():
    outcome = replay(home_from(from_home().drive(north_m=STAGE_N + RADIUS + 300, kmh=30)))
    assert legs(outcome) == WENT_HOME


def test_a_turn_beyond_the_turn_distance_passes():
    outcome = replay(home_from(stood_at_stage(120).drive(east_m=2000, kmh=40)))
    assert legs(outcome) == WENT_HOME


def test_a_loop_round_the_block_before_entering_then_a_stand_arrives():
    """Past the stage on a road 300 m east, round the block and in from the north: the farthest point came before the
    vehicle entered, outside the circle."""
    track = from_home().drive(north_m=STAGE_N - 300, kmh=50).drive(east_m=300, kmh=30).drive(north_m=600, kmh=30)
    track = track.drive(east_m=-300, kmh=30).drive(north_m=-300, kmh=20).dwell(120)
    outcome = replay(home_from(track))
    assert legs(outcome) == [(HOME, STAGE, ARRIVED), (STAGE, HOME, ARRIVED)]


def test_a_stand_after_driving_out_of_the_stage_and_back_arrives_on_the_first_entry():
    """Out through the stage's side and back in to stand: the trip reached the stage when it first entered it."""
    track = from_home().drive(north_m=STAGE_N, kmh=50).drive(east_m=200, kmh=20).drive(east_m=-200, kmh=20)
    outcome = replay(home_from(track.dwell(120).drive(east_m=900, kmh=30)))
    assert legs(outcome) == [(HOME, STAGE, ARRIVED), (STAGE, HOME, ARRIVED)]
    assert outcome.trips[0]["ended_at"] == replay(sideways()).trips[0]["ended_at"]


def test_a_stand_back_in_the_first_stage_of_a_group_arrives_on_its_first_entry():
    """Through the stage into the one beside it, and back to stand in the first: the last stage driven through is the
    other one, and the trip still reached this one when it first entered it."""
    lat, lon = offset(ALPHA, east_m=350, north_m=STAGE_N)
    grouped = ZoneSet(1, (*ZONES.zones, Zone("Next Stage", lat, lon, RADIUS, True, ZoneKind.STAGE.value)))
    track = from_home().drive(north_m=STAGE_N, kmh=50).drive(east_m=350, kmh=20).drive(east_m=-350, kmh=20)
    outcome = through(v3(**PROPOSAL_3), home_from(track.dwell(120).drive(east_m=-900, kmh=30)).positions, grouped)
    assert legs(outcome) == [(HOME, STAGE, ARRIVED), (STAGE, HOME, ARRIVED)]
    assert outcome.trips[0]["ended_at"] == replay(sideways()).trips[0]["ended_at"]


def test_a_move_to_the_next_stage_of_a_group_is_not_a_turn_and_the_next_trip_leaves_from_there():
    """Stood in the stage, out of its side and round to stand in the stage beside it, nearer home, then home: the
    drive between them drew nearer home but was no turn, so the trip ended where the vehicle turned and the next one
    left from there."""
    lat, lon = offset(ALPHA, east_m=350, north_m=STAGE_N - 250)
    grouped = ZoneSet(1, (*ZONES.zones, Zone("Near Stage", lat, lon, RADIUS, True, ZoneKind.STAGE.value)))
    track = stood_at_stage(120).drive(east_m=200, kmh=15).drive(east_m=150, north_m=-250, kmh=15).dwell(120)
    outcome = through(v3(**PROPOSAL_3), home_from(track).positions, grouped)
    assert legs(outcome) == [(HOME, "Near Stage", ARRIVED), ("Near Stage", HOME, ARRIVED)]


def test_a_watch_that_outlives_the_fallback_ends_the_trip_and_leaves_none_open():
    """Stood in the stage and parked 700 m off it for four hours, never turning for home: the trip closes once it
    outlives the fallback, as it would have had the vehicle driven on."""
    positions = stood_at_stage(120).drive(east_m=700, kmh=20).dwell(4 * 3600).drive(east_m=200, kmh=20).positions
    trips = run(None, positions, ZONES, config()).trips
    assert [(t["start_zone"], t.get("end_zone"), t.get("reason")) for t in trips] == [(HOME, STAGE, ARRIVED)]


def test_at_a_terminus_neither_rule_applies():
    stage, home = ZONES.zones[1], ZONES.zones[0]
    config = NoiseConfig(**PROPOSAL_3)
    assert [config.queue_ratio_at(z) for z in (stage, home)] == [1.5, 0.0]
    assert [config.turn_at(z) for z in (stage, home)] == [1500, 0.0]


def shown(steps: list[tuple[float, float]], ratio: float = 1.5) -> list[bool]:
    """A stay fed one fix every 20 s, each `steps` metres on from the last: whether each fix showed a stay."""
    stay, track = Stay(), Track(here=ALPHA, step_s=20)
    out = []
    for east_m, north_m in steps:
        track.glitch(east_m, north_m, speed=5)
        last = track.positions[-1]
        track.here = (last.lat, last.lon)
        out.append(stay.shown(last, 50, 300, ratio))
    return out


UP_AND_BACK = [(0.0, 30.0), (0.0, -15.0)] * 10


def test_a_stay_counts_a_queue_once_it_spans_the_stay():
    assert shown(UP_AND_BACK).index(True) == 15


def test_a_stay_does_not_count_a_straight_crawl_however_long():
    assert not any(shown([(0.0, 12.0)] * 40))


def test_with_no_queue_ratio_a_stay_counts_only_standing_still():
    assert not any(shown(UP_AND_BACK, ratio=0))


def stored(state: dict) -> dict:
    return json.loads(json.dumps(state))


def config() -> NoiseConfig:
    return NoiseConfig(loop_max_m=LOOP_MAX_M, loop_merge_s=LOOP_MERGE_S, **PROPOSAL_3)


def test_a_machine_stopped_at_any_fix_of_the_stand_and_the_watch_and_restored_ends_the_same():
    start = len(from_home().drive(north_m=STAGE_N - 300, kmh=50).positions)
    positions = sideways().positions
    whole = run(None, positions, ZONES, config())
    assert [(t["start_zone"], t["end_zone"]) for t in whole.trips] == [(HOME, STAGE), (STAGE, HOME)]
    saw = set()
    for k in range(start, start + 120):
        first = run(None, positions[:k], ZONES, config())
        pending = first.state.get("pending") or {}
        saw |= {key for key in ("stopped", "left") if key in pending}
        rest = run(stored(first.state), positions[k:], ZONES, config(), (first.cursor_time, first.cursor_seq))
        assert rest.reset is None, k
        done = [t for t in first.trips if t["status"] != "live"]
        assert done + rest.trips == whole.trips, k
        assert rest.state == whole.state, k
    assert saw == {"stopped", "left"}, "some cut fell while the stage was stood in and while the trip was watched"


@pytest.mark.parametrize("key", ["stopped", "left"])
def test_a_state_saved_before_the_watch_counted_still_reads(key):
    positions = sideways().positions
    k = next(
        k
        for k in range(1, len(positions))
        if key in (run(None, positions[:k], ZONES, config()).state.get("pending") or {})
    )
    first = run(None, positions[:k], ZONES, config())
    state = stored(first.state)
    del state["pending"][key]
    again = run(state, positions[k:], ZONES, config(), (first.cursor_time, first.cursor_seq))
    assert again.reset is None
