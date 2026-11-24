"""The v1 track fixtures of `test_engine.py`, driven through engine version 2 as the state-machine study has it: no
long stop or turn-back, a run back into its origin is RETURNED_TO_ORIGIN, and a gap still closes the trip."""

import json
import random
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from rada.trips.machine import MAX_CLOSES, MachineConfig, run
from rada.trips.trip import parse_time
from tests.trips.tracks import ALPHA, BRAVO, Track, offset, zones

NAIROBI_0250_UTC = datetime(2026, 10, 20, 23, 50, tzinfo=UTC)


def trips_of(track: Track, zone_set=None, config: MachineConfig | None = None):
    return run(None, track.positions, zone_set or zones(), config)


def test_a_batch_ends_after_as_many_closes_as_engine_apply_takes_at_the_end_of_a_time_group():
    track = Track().dwell(300)
    for leg in range(MAX_CLOSES + 5):
        track.drive(east_m=10000 if leg % 2 == 0 else -10000, kmh=80).dwell(300)
    twins = [replace(q, seq=2 * i + k) for i, p in enumerate(track.positions) for k, q in enumerate((p, p))]

    first = run(None, twins, zones())
    rest = [p for p in twins if p.time > first.cursor_time]
    second = run(first.state, rest, zones(), cursor=(first.cursor_time, first.cursor_seq))

    assert len(first.events) == MAX_CLOSES
    assert first.cursor_seq % 2 == 1, "the batch read its last time group to the end"
    assert rest and len(second.events) == 5
    starts = [e["payload"]["started_at"] for e in first.events + second.events]
    assert starts == sorted(set(starts)), "no trip is lost or closed twice where the batch was cut"


def test_a_straight_run_is_one_completed_arrival_that_passes_the_middle_stage():
    batch = trips_of(Track().dwell(300).drive(east_m=10000).dwell(300))

    [trip] = batch.trips
    assert (trip["status"], trip["reason"], trip["reasons"]) == ("done", "arrived", [])
    assert (trip["start_zone"], trip["end_zone"]) == ("Alpha Stage", "Bravo Terminus")
    assert trip["via"] == ["Alpha Stage", "Mid", "Bravo Terminus"]
    assert trip["route_key"] == "alpha-stage--bravo-terminus"
    assert abs(trip["distance_m"] - 9900) < 150
    assert (trip["max_speed"], trip["stops"]) == (40, 0)
    assert [(e["type"], e["at"]) for e in trip["events"]] == [
        ("departed", trip["started_at"]),
        ("arrived", trip["ended_at"]),
    ]
    [event] = batch.events
    assert event["type"] == "trips.trip_closed"
    assert (event["payload"]["reason"], event["payload"]["started_at"]) == ("arrived", trip["started_at"])


def test_dwelling_at_a_stage_that_is_not_a_terminus_and_driving_back_is_one_trip_returned_to_origin():
    batch = trips_of(Track().dwell(300).drive(east_m=5000).dwell(300).drive(east_m=-5000).dwell(300))

    [trip] = batch.trips
    assert (trip["status"], trip["reason"], trip["reasons"]) == ("short", "returned_to_origin", ["returned_to_origin"])
    assert trip["via"] == ["Alpha Stage", "Mid", "Alpha Stage"]
    assert [e["payload"]["reason"] for e in batch.events] == ["returned_to_origin"]


def test_turning_back_outside_every_zone_no_longer_splits_the_run():
    batch = trips_of(Track().dwell(300).drive(east_m=4000).drive(east_m=-4000).dwell(300))

    [trip] = batch.trips
    assert (trip["start_zone"], trip["end_zone"]) == ("Alpha Stage", "Alpha Stage")
    assert trip["reason"] == "returned_to_origin"
    assert abs(trip["far_point"]["m"] - 4000) < 60
    assert abs(trip["distance_m"] - 7900) < 200


def parked_in_gps_noise() -> Track:
    rng = random.Random(7)
    track = Track().dwell(300)
    for i in range(360):
        track.at += timedelta(seconds=5)
        here = offset(ALPHA, rng.uniform(-150, 150), rng.uniform(-150, 150))
        speed = 6 if i % 70 == 0 else 0
        track.emit(speed, here=offset(ALPHA, rng.uniform(-30, 30), 0) if speed else here)
    return track.dwell(300)


def test_gps_noise_while_parked_at_the_stage_makes_no_trip():
    batch = trips_of(parked_in_gps_noise())

    assert (batch.trips, batch.events) == ([], [])


def test_gps_noise_while_parked_at_the_stage_logs_no_excursion():
    assert trips_of(parked_in_gps_noise()).excursions == []


def test_a_single_gps_jump_is_ignored():
    plain = trips_of(Track().dwell(300).drive(east_m=10000).dwell(300)).trips[0]
    track = Track().dwell(300).drive(east_m=3000)
    track.glitch(north_m=5000)
    batch = trips_of(track.drive(east_m=7000).dwell(300))

    [trip] = batch.trips
    assert trip["status"] == "done"
    assert abs(trip["distance_m"] - plain["distance_m"]) < 60


def test_a_bad_first_fix_is_abandoned_after_three_consistent_rejections():
    track = Track(here=offset(ALPHA, east_m=50000)).emit(0).jump_to(ALPHA)
    batch = trips_of(track.dwell(300).drive(east_m=10000).dwell(300))

    [trip] = batch.trips
    assert (trip["start_zone"], trip["end_zone"]) == ("Alpha Stage", "Bravo Terminus")


def test_parked_overnight_with_hourly_reports_then_the_first_trip_of_the_day():
    track = Track(at=datetime(2026, 10, 20, 19, 0, tzinfo=UTC)).emit(0, ignition=False)
    track.dwell(8 * 3600, ignition=False, step_s=3600)
    batch = trips_of(track.drive(east_m=10000).dwell(300))

    [trip] = batch.trips
    assert (trip["start_zone"], trip["reason"]) == ("Alpha Stage", "arrived")
    assert parse_time(trip["started_at"]) > datetime(2026, 10, 21, 3, 0, tzinfo=UTC)


def test_a_trip_across_the_0300_operating_day_boundary_stays_one_trip():
    batch = trips_of(Track(at=NAIROBI_0250_UTC).dwell(300).drive(east_m=10000).dwell(300))

    [trip] = batch.trips
    assert parse_time(trip["started_at"]) < datetime(2026, 10, 21, 0, 0, tzinfo=UTC) < parse_time(trip["ended_at"])


def test_a_long_stop_outside_every_zone_no_longer_closes_the_trip_but_counts_as_a_stop():
    track = Track().dwell(300).drive(east_m=3000)
    stopped_at = track.at
    batch = trips_of(track.dwell(50 * 60).drive(east_m=-3000).dwell(300))

    [trip] = batch.trips
    assert (trip["reason"], trip["stops"]) == ("returned_to_origin", 1)
    assert parse_time(trip["ended_at"]) > stopped_at + timedelta(minutes=50)


def test_ignition_off_outside_a_zone_leaves_the_trip_open():
    batch = trips_of(Track().dwell(300).drive(east_m=3000).dwell(11 * 60, ignition=False))

    assert [(t["status"], t["ended_at"]) for t in batch.trips] == [("live", None)]
    assert batch.events == []


def test_a_trip_open_past_the_timeout_closes_where_it_was_last_seen():
    batch = trips_of(Track().dwell(300).drive(east_m=3000).dwell(400), config=MachineConfig(timeout_fallback_s=600))

    [trip] = batch.trips
    assert (trip["status"], trip["reason"], trip["reasons"]) == ("short", "timeout", ["timeout"])
    assert trip["end_zone"] is None
    assert [e["type"] for e in trip["events"]] == ["departed", "closed"]


def test_a_data_gap_closes_the_trip_at_the_last_known_position():
    track = Track().dwell(300).drive(east_m=3000)
    last_seen = track.at
    batch = trips_of(track.gap(40 * 60).jump_to(BRAVO).dwell(300).drive(east_m=-10000).dwell(300))

    first, second = batch.trips
    assert (first["status"], first["reason"], first["route_key"]) == ("short", "gap", "alpha-stage--gap")
    assert parse_time(first["ended_at"]) == last_seen
    assert (second["start_zone"], second["end_zone"], second["status"]) == ("Bravo Terminus", "Alpha Stage", "done")


def test_leaving_the_stage_briefly_and_coming_back_is_an_excursion_not_a_trip():
    batch = trips_of(Track().dwell(300).drive(east_m=400).drive(east_m=-400).dwell(300))

    assert (batch.trips, batch.events) == ([], [])
    [excursion] = batch.excursions
    assert excursion["zone"] == "Alpha Stage" and excursion["returned_at"] is not None


def test_stops_of_twenty_seconds_or_more_are_counted():
    track = Track().dwell(300).drive(east_m=3000).dwell(60).drive(east_m=3000).dwell(10)
    batch = trips_of(track.drive(east_m=4000).dwell(300))

    [trip] = batch.trips
    assert trip["stops"] == 1


def test_quarantined_and_poor_fixes_are_consumed_but_ignored():
    track = Track().dwell(300).drive(east_m=3000)
    for _ in range(20):
        track.at += timedelta(seconds=5)
        track.emit(40, here=offset(track.here, east_m=900), quarantined=True)
        track.at += timedelta(seconds=5)
        track.emit(40, here=offset(track.here, north_m=900), sats=2)
    batch = trips_of(track)

    [trip] = batch.trips
    assert trip["status"] == "live"
    assert abs(trip["distance_m"] - 2900) < 100
    assert (batch.cursor_time, batch.cursor_seq) == (track.at, track.seq)


def test_an_older_position_is_ignored_and_the_cursor_never_retreats():
    track = Track().dwell(300).drive(east_m=3000)
    batch = run(None, [*track.positions, track.positions[5]], zones())

    assert batch.cursor_time == track.positions[-1].time
    assert abs(batch.trips[0]["distance_m"] - 2900) < 100


def test_an_open_trip_is_reported_live_without_an_event():
    batch = trips_of(Track().dwell(300).drive(east_m=3000))

    [trip] = batch.trips
    assert (trip["status"], trip["ended_at"], trip["route_key"]) == ("live", None, "alpha-stage--live")
    assert "reason" not in trip
    assert batch.events == []


def test_republishing_the_zone_set_while_parked_starts_no_trip():
    track = Track().dwell(300)
    first = run(None, track.positions, zones(version=1))
    more = Track(at=track.at, here=ALPHA).dwell(300).drive(east_m=10000).dwell(300)
    second = run(first.state, more.positions, zones(version=2), cursor=(first.cursor_time, first.cursor_seq))

    [trip] = second.trips
    assert (trip["start_zone"], trip["zone_set_version"]) == ("Alpha Stage", 2)


def test_without_main_zones_every_zone_is_a_terminus():
    batch = trips_of(Track().dwell(300).drive(east_m=5000).dwell(300), zone_set=zones(main=False))

    [trip] = batch.trips
    assert (trip["end_zone"], trip["status"]) == ("Mid", "done")


SHORT_TIMEOUT = MachineConfig(timeout_fallback_s=900)
SCENARIO = (
    Track()
    .dwell(300)
    .drive(east_m=400)
    .drive(east_m=-400)
    .dwell(300)
    .drive(east_m=10000)
    .dwell(300)
    .drive(east_m=-3000)
    .drive(east_m=3000)
    .dwell(300)
    .drive(east_m=-3000)
    .gap(40 * 60)
    .jump_to(BRAVO)
    .dwell(300)
    .drive(east_m=-3000)
    .dwell(1000)
)


@pytest.mark.parametrize("size", [1, 7, 50, 333, len(SCENARIO.positions)])
def test_batches_of_any_size_produce_the_same_trips_excursions_and_state(size):
    whole = run(None, SCENARIO.positions, zones(), SHORT_TIMEOUT)
    state, cursor, seen, excursions = None, None, {}, []
    for i in range(0, len(SCENARIO.positions), size):
        batch = run(json.loads(json.dumps(state)), SCENARIO.positions[i : i + size], zones(), SHORT_TIMEOUT, cursor)
        state, cursor = batch.state, (batch.cursor_time, batch.cursor_seq)
        seen.update({t["started_at"]: t for t in batch.trips})
        excursions += batch.excursions

    assert state == whole.state
    assert sorted(seen.values(), key=lambda t: t["started_at"]) == whole.trips
    assert excursions == whole.excursions


def test_the_scenario_exercises_every_stage_a_close_reason_and_an_excursion():
    batch = run(None, SCENARIO.positions, zones(), SHORT_TIMEOUT)

    assert [e["payload"]["reason"] for e in batch.events] == ["arrived", "returned_to_origin", "gap", "timeout"]
    assert [x["returned_at"] is not None for x in batch.excursions] == [True]


def test_payloads_meet_the_engine_apply_rules_and_the_state_is_small():
    batch = run(None, SCENARIO.positions, zones(), SHORT_TIMEOUT)

    assert len(json.dumps(batch.state)) < 64 * 1024
    for trip in batch.trips:
        assert trip["status"] in {"done", "short"}
        assert trip["reasons"] == ([] if trip["reason"] == "arrived" else [trip["reason"]])
        assert parse_time(trip["ended_at"]) > parse_time(trip["started_at"])
        assert [e["at"] for e in trip["events"]] == [trip["started_at"], trip["ended_at"]]
    assert [t["reason"] for t in batch.trips] == [e["payload"]["reason"] for e in batch.events]
    assert len({len(t["started_at"]) for t in batch.trips}) == 1
