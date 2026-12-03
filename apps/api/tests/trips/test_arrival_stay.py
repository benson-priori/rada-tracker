"""An arrival needs a stay: entering a terminus only makes the arrival pending, a stay in the zone confirms it at the
entry, and leaving without one is a pass. Every track here is synthetic."""

import json
from datetime import timedelta

import pytest

from rada.trips import outings
from rada.trips.events import StateReset
from rada.trips.machine import (
    MAX_STAY_FIXES,
    STATE_SCHEMA,
    STATE_SCHEMA_BEFORE_STAY,
    MachineConfig,
    Stay,
    cut,
    run,
)
from rada.trips.outings import NoiseConfig
from rada.trips.positions import Position
from rada.trips.trip import parse_time
from rada.trips.zones import Zone, ZoneSet
from tests.trips.scenarios.cbd import loops, stage_zones, through, v3
from tests.trips.tracks import ALPHA, BRAVO, MID, T0, Track, offset, zones

STAY = MachineConfig(arrive_min_stay_s=45, arrive_stay_m=50)
SWITCH_ON = MachineConfig(arrive_min_stay_s=60, arrive_stay_m=50)
"""What the 60-day replay recommends switching the stay on with."""
OFF = MachineConfig()
PRE_STAY_KEYS = {"schema", "state", "zone", "trip", "exit", "progress", "tracker", "last", "jumps", "still_since"}
"""Every key a state held before the stay existed."""


def termini() -> ZoneSet:
    """Alpha and Bravo, with a highway jam spot halfway that nightly learning took for a terminus."""
    return ZoneSet(
        1,
        (
            Zone("Alpha Stage", ALPHA[0], ALPHA[1], 100, True),
            Zone("Jam Spot", MID[0], MID[1], 100, True),
            Zone("Bravo Terminus", BRAVO[0], BRAVO[1], 100, True),
        ),
    )


def from_alpha() -> Track:
    return Track(here=ALPHA).dwell(60)


def to_bravo() -> Track:
    """Alpha to Bravo past Mid, a plain stage, the last fix at Bravo's centre."""
    return from_alpha().drive(east_m=10000)


def closed(trips: list[dict]) -> list[dict]:
    return [t for t in trips if t["status"] != "live"]


def stored(state: dict) -> dict:
    return json.loads(json.dumps(state))


def today(track: Track, zone_set: ZoneSet | None = None) -> list[dict]:
    """What arriving on entry makes of `track`: the closes as they are written today."""
    return closed(run(None, track.positions, zone_set or zones(), OFF).trips)


def still(track: Track, seconds: int, speed: int = 0) -> Track:
    for _ in range(seconds // track.step_s):
        track.at += timedelta(seconds=track.step_s)
        track.emit(speed)
    return track


def test_driving_through_a_terminus_without_staying_is_a_pass_and_the_trip_goes_on():
    track = still(to_bravo(), 120)
    assert [(t["start_zone"], t["end_zone"]) for t in today(track, termini())] == [
        ("Alpha Stage", "Jam Spot"),
        ("Jam Spot", "Bravo Terminus"),
    ], "arriving on entry cuts the run at the jam spot"

    [trip] = closed(run(None, track.positions, termini(), STAY).trips)
    assert (trip["start_zone"], trip["end_zone"], trip["status"], trip["reason"]) == (
        "Alpha Stage",
        "Bravo Terminus",
        "done",
        "arrived",
    )
    assert trip["via"] == ["Alpha Stage", "Jam Spot", "Bravo Terminus"]


def test_a_jam_crawl_through_a_terminus_never_stays_put_so_it_passes():
    track = still(from_alpha().drive(east_m=4800).drive(east_m=400, kmh=7).drive(east_m=4800), 60)
    [trip] = closed(run(None, track.positions, termini(), STAY).trips)
    assert (trip["start_zone"], trip["end_zone"], trip["via"][1]) == ("Alpha Stage", "Bravo Terminus", "Jam Spot")


def test_a_stay_confirms_the_arrival_closed_at_the_entry_with_the_figures_it_had_then():
    track = to_bravo().drive(east_m=30, kmh=5)
    still(track, 60)
    [expected] = today(track)

    batch = run(None, track.positions, zones(), STAY)
    [got] = closed(batch.trips)
    assert got == expected, "the close time, distance, stops, top speed and timeline are those of the entry"
    assert batch.events == run(None, track.positions, zones(), OFF).events

    positions = track.positions
    confirmed = next(k for k in range(len(positions)) if closed(run(None, positions[: k + 1], zones(), STAY).trips))
    [live] = run(None, positions[:confirmed], zones(), STAY).trips
    assert live["status"] == "live" and live["distance_m"] >= expected["distance_m"] + 25, "the creep is not counted"
    entered = parse_time(expected["ended_at"])
    assert timedelta(seconds=45) <= positions[confirmed].time - entered <= timedelta(seconds=55)


def test_a_pending_arrival_leaves_the_trip_live_and_holds_the_close_the_stale_job_writes():
    track = still(to_bravo(), 30)
    [expected] = today(track)
    batch = run(None, track.positions, zones(), STAY)

    [live] = batch.trips
    assert (live["status"], live["start_zone"]) == ("live", "Alpha Stage")
    assert batch.state["schema"] == STATE_SCHEMA and batch.state["state"] == "en_route"
    pending = stored(batch.state)["pending"]
    assert pending["closed"]["trip"] == stored(expected)
    assert pending["closed"]["event"]["payload"]["reason"] == "arrived"
    assert pending["zone"]["name"] == "Bravo Terminus" and pending["excursion"] is None


def test_a_drop_and_go_shorter_than_the_stay_is_a_pass():
    track = still(to_bravo(), 30).drive(east_m=3000)
    batch = run(None, track.positions, zones(), STAY)
    assert closed(batch.trips) == []
    [live] = batch.trips
    assert live["status"] == "live" and live["via"][-1] == "Bravo Terminus"
    assert "pending" not in batch.state


def test_at_the_recommended_minute_a_minute_at_the_terminus_arrives_and_a_50_second_drop_and_go_passes():
    stays = still(to_bravo(), 70)
    assert closed(run(None, stays.positions, zones(), SWITCH_ON).trips) == today(stays)

    drop = still(to_bravo(), 50).drive(east_m=3000)
    [live] = run(None, drop.positions, zones(), SWITCH_ON).trips
    assert live["status"] == "live" and live["via"][-1] == "Bravo Terminus"
    assert closed(run(None, drop.positions, zones(), STAY).trips) == today(drop), "45 s would have taken it"


def test_speed_plays_no_part_a_fix_reporting_speed_while_standing_still_still_stays():
    track = still(to_bravo(), 60, speed=35)
    assert closed(run(None, track.positions, zones(), STAY).trips) == today(track)


def test_one_fix_beyond_the_stay_radius_starts_the_stay_again_from_the_fix_after_it():
    track = still(to_bravo(), 25)
    track.at += timedelta(seconds=5)
    track.emit(0, here=offset(BRAVO, east_m=60))
    restarted = len(track.positions) + 1
    still(track, 50)
    positions = track.positions

    assert closed(run(None, positions[: restarted + 8], zones(), STAY).trips) == []
    [trip] = closed(run(None, positions[: restarted + 9], zones(), STAY).trips)
    assert trip == today(track)[0]


def test_a_fix_after_a_silence_near_where_the_tracker_fell_quiet_confirms_by_the_time_elapsed():
    track = to_bravo().gap(120).emit(0)
    assert closed(run(None, track.positions, zones(), STAY).trips) == today(track)


def test_a_fix_after_a_short_silence_farther_than_the_stay_radius_shows_no_stay():
    track = to_bravo().gap(120).jump_to(offset(BRAVO, east_m=80)).emit(0).drive(east_m=3000)
    batch = run(None, track.positions, zones(), STAY)
    assert closed(batch.trips) == [] and batch.trips[0]["via"][-1] == "Bravo Terminus"


def test_a_tracker_silent_in_the_terminus_for_longer_than_the_gap_limit_arrived_at_the_entry():
    track = to_bravo().gap(3600).jump_to(offset(BRAVO, east_m=3000)).emit(40)
    [trip] = closed(run(None, track.positions, zones(), STAY).trips)
    assert trip == today(to_bravo())[0]


def test_one_fix_outside_before_a_silence_is_a_stray_so_the_tracker_arrived_as_the_stale_job_takes_it():
    track = to_bravo().drive(east_m=240)
    del track.positions[-2:]
    track.gap(3600).emit(0)
    [trip] = closed(run(None, track.positions, zones(), STAY).trips)
    assert trip == today(to_bravo())[0]


def test_a_tracker_that_left_the_terminus_before_falling_silent_passed_it_and_the_trip_ends_at_the_gap():
    track = to_bravo().drive(east_m=240)
    del track.positions[-1:]
    track.gap(3600).emit(0)
    [trip] = closed(run(None, track.positions, zones(), STAY).trips)
    assert (trip["reason"], trip["end_zone"], trip["via"][-1]) == ("gap", None, "Bravo Terminus")


def test_a_span_that_ends_inside_the_terminus_arrived_at_the_entry():
    batch = run(None, to_bravo().positions, zones(), STAY)
    trips, excursions = cut(batch.state, STAY)
    assert trips == today(to_bravo()) and excursions == []


def test_gps_jitter_at_the_edge_of_the_terminus_does_not_end_the_stay():
    track = from_alpha().drive(east_m=9905)
    track.at += timedelta(seconds=5)
    track.emit(0, here=offset(BRAVO, east_m=-92))
    for i in range(12):
        track.at += timedelta(seconds=5)
        track.emit(0, here=offset(BRAVO, east_m=-104 if i % 2 == 0 else -93))
    [trip] = closed(run(None, track.positions, zones(), STAY).trips)
    assert trip == today(track)[0]


def test_coming_back_into_a_terminus_after_passing_it_arrives_at_the_second_entry():
    track = still(to_bravo().drive(east_m=400).drive(east_m=-400), 60)
    [first_entry] = today(to_bravo())
    [trip] = closed(run(None, track.positions, zones(), STAY).trips)
    assert (trip["end_zone"], trip["reason"], trip["via"]) == (
        "Bravo Terminus",
        "arrived",
        ["Alpha Stage", "Mid", "Bravo Terminus"],
    )
    assert parse_time(trip["ended_at"]) - parse_time(first_entry["ended_at"]) > timedelta(seconds=60)
    assert 600 <= trip["distance_m"] - first_entry["distance_m"] <= 1000


def test_turning_the_stay_off_confirms_a_pending_arrival_at_the_next_fix():
    track = still(to_bravo(), 10)
    first = run(None, track.positions, zones(), STAY)
    still(track, 5)
    rest = run(stored(first.state), track.positions[-1:], zones(), OFF, (first.cursor_time, first.cursor_seq))
    assert closed(rest.trips) == today(track) and "pending" not in rest.state


@pytest.mark.parametrize("stay_m", [10.0, 50.0, 150.0])
def test_with_the_stay_off_every_track_runs_and_is_stored_exactly_as_today(stay_m):
    tracks = [
        (still(to_bravo(), 120), termini()),
        (still(to_bravo().drive(east_m=400).drive(east_m=-400), 60), termini()),
        (to_bravo().gap(3600).emit(0), zones()),
        (still(from_alpha().drive(east_m=10000).drive(east_m=-10000), 60), zones()),
        (loops(3), stage_zones()),
    ]
    for track, zone_set in tracks:
        for engine, config in ((run, MachineConfig), (outings.run, NoiseConfig)):
            off = engine(None, track.positions, zone_set, config(arrive_min_stay_s=0, arrive_stay_m=stay_m))
            assert off == engine(None, track.positions, zone_set, config())
            assert set(off.state) - {
                "held",
                "held_until",
                "merging",
                "service_out",
                "from_zone",
                "left",
                "waiting",
            } == (PRE_STAY_KEYS)
            assert off.state["schema"] in (STATE_SCHEMA_BEFORE_STAY, outings.STATE_SCHEMA_BEFORE_STAY)


def test_v3_holding_loops_that_pause_at_the_stage_are_the_same_noise_run_with_the_stay_on():
    off = through(v3(), loops(3).positions, stage_zones())
    on = through(v3(arrive_min_stay_s=45, arrive_stay_m=50), loops(3).positions, stage_zones())
    assert (on.trips, on.noise) == (off.trips, off.noise)


def test_v3_judges_a_return_to_the_stage_on_the_confirmed_arrival_and_holds_the_loop_meanwhile():
    track = Track().dwell(300).drive(east_m=1000).drive(east_m=-1000).dwell(30)
    batch = outings.run(None, track.positions, stage_zones(), NoiseConfig(arrive_min_stay_s=45))
    assert batch.excursions == [] and batch.state["schema"] == outings.STATE_SCHEMA
    pending = stored(batch.state)["pending"]
    assert pending["closed"] is None and (pending["excursion"]["kind"], pending["excursion"]["loops"]) == ("loop", 1)


def test_a_state_saved_before_the_stay_existed_carries_on_under_it():
    track = from_alpha().drive(east_m=7000)
    first = run(None, track.positions, zones(), OFF)
    assert set(first.state) == PRE_STAY_KEYS and first.state["schema"] == STATE_SCHEMA_BEFORE_STAY
    start = len(track.positions)
    still(track.drive(east_m=3000), 60)

    rest = run(stored(first.state), track.positions[start:], zones(), STAY, (first.cursor_time, first.cursor_seq))
    assert rest.reset is None
    [trip] = closed(rest.trips)
    assert (trip["start_zone"], trip["end_zone"], trip["reason"]) == ("Alpha Stage", "Bravo Terminus", "arrived")


def test_a_version_3_state_saved_before_the_stay_existed_carries_on_under_it():
    track = from_alpha().drive(east_m=7000)
    first = outings.run(None, track.positions, zones(), NoiseConfig())
    assert first.state["schema"] == outings.STATE_SCHEMA_BEFORE_STAY and "pending" not in first.state
    start = len(track.positions)
    still(track.drive(east_m=3000), 60)

    stay = NoiseConfig(arrive_min_stay_s=45)
    rest = outings.run(
        stored(first.state), track.positions[start:], zones(), stay, (first.cursor_time, first.cursor_seq)
    )
    assert rest.reset is None and [t["reason"] for t in closed(rest.trips)] == ["arrived"]


def test_a_machine_stopped_at_any_fix_of_a_pending_arrival_and_restored_ends_the_same():
    track = still(still(to_bravo(), 30).drive(east_m=400).drive(east_m=-400), 60)
    positions = track.positions
    whole = run(None, positions, zones(), STAY)
    for k in range(len(positions) - 40, len(positions)):
        first = run(None, positions[:k], zones(), STAY)
        rest = run(stored(first.state), positions[k:], zones(), STAY, (first.cursor_time, first.cursor_seq))
        assert rest.reset is None, k
        assert closed(first.trips) + rest.trips == whole.trips, k
        assert first.events + rest.events == whole.events, k
        assert rest.state == whole.state, k


def test_a_state_holding_a_pending_arrival_is_never_read_by_the_other_engine():
    v2_pending = run(None, still(to_bravo(), 10).positions, zones(), STAY).state
    assert outings.run(v2_pending, [], zones(), NoiseConfig()).reset is StateReset.UNKNOWN_SCHEMA
    v3_pending = outings.run(None, still(to_bravo(), 10).positions, zones(), NoiseConfig(arrive_min_stay_s=45)).state
    assert v3_pending["schema"] == outings.STATE_SCHEMA
    assert run(v3_pending, [], zones(), STAY).reset is StateReset.UNKNOWN_SCHEMA


@pytest.mark.parametrize(
    "broken",
    [
        lambda s: {k: v for k, v in s.items() if k != "pending"},
        lambda s: s | {"state": "at_terminus", "zone": s["pending"]["zone"]},
        lambda s: s | {"pending": s["pending"] | {"zone": None}},
        lambda s: (
            s | {"pending": s["pending"] | {"stay": [["2026-10-20T05:00:00+00:00", 0, 0]] * (MAX_STAY_FIXES + 1)}}
        ),
        lambda s: s | {"pending": s["pending"] | {"excursion": {"kind": "loop"}}},
    ],
)
def test_a_pending_arrival_the_machine_cannot_read_starts_it_fresh_and_says_why(broken):
    state = stored(run(None, still(to_bravo(), 10).positions, zones(), STAY).state)
    batch = run(broken(state), [], zones(), STAY)
    assert batch.reset is StateReset.STATE_INVALID


def fix(seconds: float, east_m: float = 0.0) -> Position:
    return Position(1, T0 + timedelta(seconds=seconds), *offset(BRAVO, east_m=east_m), 0, 9)


def test_a_stay_keeps_only_the_fixes_a_later_stay_could_be_measured_from():
    stay = Stay()
    for s in range(0, 60, 5):
        assert not stay.shown(fix(s, east_m=0 if s % 10 else 70), 50, 45)
    assert [round((t - T0).total_seconds()) for t, _, _ in stay.fixes] == list(range(10, 60, 5))
    assert not stay.shown(fix(99), 50, 45), "44 s since the oldest fix of the run back from it"
    assert stay.shown(fix(100), 50, 45)


def test_a_stay_holds_at_most_its_bound_of_fixes_whatever_a_tracker_sends():
    stay = Stay()
    for s in range(MAX_STAY_FIXES + 100):
        stay.shown(fix(s), 50, 3600)
    assert len(stay.fixes) == MAX_STAY_FIXES
