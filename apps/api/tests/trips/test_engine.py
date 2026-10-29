import json
import random
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from rada.trips.engine import MAX_CLOSES, EngineConfig, run
from rada.trips.trip import RESERVED, parse_time, route_key, slug, slug_plain
from tests.trips.tracks import ALPHA, BRAVO, T0, Track, offset, zones

NAIROBI_0250_UTC = datetime(2026, 10, 20, 23, 50, tzinfo=UTC)


def trips_of(track: Track, zone_set=None, config: EngineConfig | None = None):
    return run(None, track.positions, zone_set or zones(), config)


def closed(batch):
    return [t for t in batch.trips if t["status"] != "live"]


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


def test_a_straight_run_is_one_done_trip_that_passes_the_middle_stage():
    batch = trips_of(Track().dwell(300).drive(east_m=10000).dwell(300))

    [trip] = batch.trips
    assert trip["status"] == "done"
    assert (trip["start_zone"], trip["end_zone"]) == ("Alpha Stage", "Bravo Terminus")
    assert trip["via"] == ["Alpha Stage", "Mid", "Bravo Terminus"]
    assert trip["route_key"] == "alpha-stage--bravo-terminus"
    assert abs(trip["distance_m"] - 9900) < 150
    assert trip["max_speed"] == 40
    assert trip["stops"] == 0
    [event] = batch.events
    assert event["type"] == "trips.trip_closed"
    assert event["payload"]["reason"] == "arrived"
    assert event["payload"]["started_at"] == trip["started_at"]


def test_dwelling_at_an_intermediate_stage_is_a_short_turn_and_the_way_back_is_a_trip():
    batch = trips_of(Track().dwell(300).drive(east_m=5000).dwell(300).drive(east_m=-5000).dwell(300))

    out, back = batch.trips
    assert (out["status"], out["end_zone"], out["route_key"]) == ("short", "Mid", "alpha-stage--mid")
    assert (back["status"], back["start_zone"], back["end_zone"]) == ("done", "Mid", "Alpha Stage")
    assert [e["payload"]["reason"] for e in batch.events] == ["short_turn", "arrived"]


def test_turning_back_outside_every_zone_splits_the_run_at_the_far_point():
    batch = trips_of(Track().dwell(300).drive(east_m=4000).drive(east_m=-4000).dwell(300))

    out, back = batch.trips
    assert (out["status"], out["end_zone"], out["route_key"]) == ("short", None, "alpha-stage--turned-back")
    assert abs(out["far_point"]["m"] - 4000) < 60
    assert abs(out["distance_m"] - 3900) < 120
    assert back["started_at"] == out["ended_at"]
    assert (back["status"], back["start_zone"], back["end_zone"]) == ("done", None, "Alpha Stage")
    assert back["route_key"] == "outside--alpha-stage"
    assert abs(back["distance_m"] - 4000) < 120
    turned = batch.events[0]["payload"]
    assert turned["reason"] == "turned_back"
    assert abs(turned["end"]["lat"] - ALPHA[0]) < 1e-3


def test_turn_back_detection_can_be_switched_off_for_loop_routes():
    batch = trips_of(
        Track().dwell(300).drive(east_m=4000).drive(east_m=-4000).dwell(300),
        config=EngineConfig(turn_back_m=None),
    )

    [loop] = batch.trips
    assert (loop["start_zone"], loop["end_zone"], loop["status"]) == ("Alpha Stage", "Alpha Stage", "done")


def test_gps_noise_while_parked_at_the_stage_makes_no_trip():
    rng = random.Random(7)
    track = Track().dwell(300)
    for i in range(360):
        track.at += timedelta(seconds=5)
        here = offset(ALPHA, rng.uniform(-150, 150), rng.uniform(-150, 150))
        speed = 6 if i % 70 == 0 else 0
        track.emit(speed, here=offset(ALPHA, rng.uniform(-30, 30), 0) if speed else here)
    track.dwell(300)

    batch = trips_of(track)

    assert batch.trips == []
    assert batch.events == []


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
    assert trip["start_zone"] == "Alpha Stage"
    assert parse_time(trip["started_at"]) > datetime(2026, 10, 21, 3, 0, tzinfo=UTC)


def test_a_trip_across_the_0300_operating_day_boundary_stays_one_trip():
    batch = trips_of(Track(at=NAIROBI_0250_UTC).dwell(300).drive(east_m=10000).dwell(300))

    [trip] = batch.trips
    assert parse_time(trip["started_at"]) < datetime(2026, 10, 21, 0, 0, tzinfo=UTC) < parse_time(trip["ended_at"])


def test_a_long_stop_outside_every_zone_closes_the_trip_where_it_stopped():
    track = Track().dwell(300).drive(east_m=3000)
    stopped_at = track.at + timedelta(seconds=5)
    batch = trips_of(track.dwell(50 * 60).drive(east_m=-3000).dwell(300))

    [trip] = batch.trips
    assert (trip["status"], trip["route_key"]) == ("short", "alpha-stage--long-stop")
    assert parse_time(trip["ended_at"]) == stopped_at
    assert batch.events[0]["payload"]["reason"] == "long_stop"


def test_ignition_off_outside_a_zone_closes_the_trip_after_ten_minutes():
    parked = trips_of(Track().dwell(300).drive(east_m=3000).dwell(11 * 60, ignition=False))
    waiting = trips_of(Track().dwell(300).drive(east_m=3000).dwell(9 * 60, ignition=False))

    assert [t["status"] for t in parked.trips] == ["short"]
    assert [t["status"] for t in waiting.trips] == ["live"]


def test_a_data_gap_closes_the_trip_at_the_last_known_position():
    track = Track().dwell(300).drive(east_m=3000)
    last_seen = track.at
    batch = trips_of(track.gap(40 * 60).jump_to(BRAVO).dwell(300).drive(east_m=-10000).dwell(300))

    first, second = batch.trips
    assert (first["status"], first["route_key"]) == ("short", "alpha-stage--gap")
    assert parse_time(first["ended_at"]) == last_seen
    assert (second["start_zone"], second["end_zone"], second["status"]) == ("Bravo Terminus", "Alpha Stage", "done")


def test_leaving_the_stage_briefly_and_coming_back_is_not_a_trip():
    batch = trips_of(Track().dwell(300).drive(east_m=400).drive(east_m=-400).dwell(300))

    assert batch.trips == []
    assert batch.events == []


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
    late = track.positions[5]
    batch = run(None, [*track.positions, late], zones())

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


SCENARIO = (
    Track()
    .dwell(300)
    .drive(east_m=5000)
    .dwell(300)
    .drive(east_m=5000)
    .dwell(300)
    .drive(east_m=-4000)
    .drive(east_m=2500)
    .dwell(11 * 60, ignition=False)
)


@pytest.mark.parametrize("size", [1, 7, 50, 333, len(SCENARIO.positions)])
def test_batches_of_any_size_produce_the_same_trips_and_state(size):
    whole = run(None, SCENARIO.positions, zones())
    state, cursor, seen = None, None, {}
    for i in range(0, len(SCENARIO.positions), size):
        batch = run(json.loads(json.dumps(state)), SCENARIO.positions[i : i + size], zones(), cursor=cursor)
        state, cursor = batch.state, (batch.cursor_time, batch.cursor_seq)
        seen.update({t["started_at"]: t for t in batch.trips})

    assert state == whole.state
    assert sorted(seen.values(), key=lambda t: t["started_at"]) == whole.trips


def test_the_scenario_exercises_every_close_reason_but_gap():
    reasons = {e["payload"]["reason"] for e in run(None, SCENARIO.positions, zones()).events}

    assert reasons == {"short_turn", "arrived", "turned_back", "long_stop"}


def test_payloads_meet_the_engine_apply_rules_and_the_state_is_small():
    batch = run(None, SCENARIO.positions, zones())

    assert len(json.dumps(batch.state)) < 64 * 1024
    for trip in batch.trips:
        assert re.fullmatch(r"[a-z0-9-]{1,60}", trip["route_key"])
        assert trip["status"] in {"live", "done", "short"}
        started = parse_time(trip["started_at"])
        assert started.tzinfo is not None
        if trip["status"] != "live":
            assert parse_time(trip["ended_at"]) > started
    assert [t["reason"] for t in batch.trips] == [e["payload"]["reason"] for e in batch.events]
    assert len(batch.events) <= 100
    assert all(re.fullmatch(r"[a-z_]+[.][a-z_]+", e["type"]) for e in batch.events)
    assert len({len(t["started_at"]) for t in batch.trips}) == 1


def test_an_unknown_state_schema_starts_fresh_and_says_so():
    batch = run({"schema": 999, "trip": {"nonsense": True}}, Track().dwell(300).positions, zones())

    assert batch.reset == "unknown_schema"
    assert batch.state["trip"] is None
    assert batch.state["visit"]["established"] is True


MID_TRIP = run(None, Track().dwell(300).drive(east_m=3000).positions, zones()).state


@pytest.mark.parametrize(
    "broken",
    [
        {**MID_TRIP, "trip": {**MID_TRIP["trip"], "far": None}},
        {**MID_TRIP, "trip": {k: v for k, v in MID_TRIP["trip"].items() if k != "started_at"}},
        {**MID_TRIP, "last": {**MID_TRIP["last"], "time": "yesterday"}},
        {**MID_TRIP, "last": {**MID_TRIP["last"], "time": "2026-10-20T05:00:00"}},
        {**MID_TRIP, "visit": [1, 2]},
        {**MID_TRIP, "jumps": "many"},
    ],
    ids=["far-null", "no-start", "bad-time", "naive-time", "visit-list", "jumps-text"],
)
def test_a_malformed_state_starts_fresh_and_says_so_rather_than_failing_every_batch(broken):
    after = Track(at=T0 + timedelta(hours=1), here=ALPHA).dwell(300).drive(east_m=10000).dwell(300)
    batch = run(broken, after.positions, zones(), cursor=(T0, 0))

    assert batch.reset == "state_invalid"
    assert [(t["status"], t["route_key"]) for t in batch.trips] == [("done", "alpha-stage--bravo-terminus")]


def test_a_first_batch_and_a_restored_state_are_not_resets():
    first = run(None, Track().dwell(300).drive(east_m=3000).positions, zones())
    assert first.reset is None
    later = run(json.loads(json.dumps(first.state)), [], zones(), cursor=(first.cursor_time, first.cursor_seq))
    assert later.reset is None
    assert later.state == first.state
    assert run({}, [], zones()).reset is None


def test_naive_times_are_refused():
    from rada.trips.positions import Position

    with pytest.raises(ValueError, match="position_time_naive"):
        Position(1, T0.replace(tzinfo=None), 0.1, 0.1, 0, 9)


def test_a_route_key_splits_one_way_so_different_pairs_of_stages_never_share_one():
    def key(start, end):
        return route_key(start, slug(end, "outside"))

    assert key("Kencom Stage", "Ngara") != key("Kencom", "Stage Ngara")
    assert key("Kencom Stage", "Ngara") == "kencom-stage--ngara"
    assert key(None, "Kencom") == "outside--kencom"


def test_long_names_cut_to_the_same_prefix_keep_distinct_slugs():
    a = slug("Githurai Forty Five Stage Number One", "outside")
    b = slug("Githurai Forty Five Stage Number Two", "outside")
    assert a != b
    assert all(len(s) <= 29 and re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", s) for s in (a, b))
    assert slug("githurai forty five stage number one!", "outside") == a


@pytest.mark.parametrize("name", ["Live", "GAP", "Long Stop", "turned back", "Stale", "Outside"])
def test_a_zone_named_like_an_engine_word_cannot_pass_for_it(name):
    s = slug(name, "outside")
    assert s not in RESERVED and s.startswith(slug_plain(name) + "-") and len(s) <= 29


def test_ordinary_names_keep_their_plain_slug():
    assert [slug(n, "outside") for n in ("Kencom", "Githurai 45", " Ngara  Stage ")] == [
        "kencom",
        "githurai-45",
        "ngara-stage",
    ]
