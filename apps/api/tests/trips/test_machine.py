import json
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from rada.trips import machine as engine
from rada.trips.machine import MachineConfig, State, TripMachine, ZoneTracker, cut, run
from rada.trips.trip import parse_time
from rada.trips.zones import Zone
from tests.trips.tracks import ALPHA, Track, offset, zones


def machine(track: Track, config: MachineConfig | None = None) -> TripMachine:
    m = TripMachine(config or MachineConfig())
    for p in track.positions:
        m.observe(p, zones())
    return m


def at_alpha() -> Track:
    return Track(here=ALPHA).dwell(60)


def test_a_run_from_one_terminus_to_another_is_a_completed_arrival_timed_at_the_midpoints():
    t = at_alpha()
    parked = t.positions[-1].time
    m = machine(t.drive(east_m=10000).dwell(60))
    trips, events, excursions = m.take()
    assert [(x["status"], x["reason"], x["reasons"], x["start_zone"], x["end_zone"]) for x in trips] == [
        ("done", "arrived", [], "Alpha Stage", "Bravo Terminus")
    ]
    leaves_between_the_first_drive_ping_at_56_m_and_the_second_at_111_m = parked + timedelta(seconds=7.5)
    assert parse_time(trips[0]["started_at"]) == leaves_between_the_first_drive_ping_at_56_m_and_the_second_at_111_m
    assert [e["type"] for e in trips[0]["events"]] == ["departed", "arrived"]
    assert len(events) == 1 and excursions == []
    assert m.state is State.AT_TERMINUS and m.zone and m.zone.name == "Bravo Terminus"


def test_one_stray_ping_outside_the_terminus_changes_nothing():
    m = machine(at_alpha().glitch(east_m=150).dwell(60))
    assert m.take() == ([], [], [])
    assert m.state is State.AT_TERMINUS


def test_parked_fixes_outside_the_terminus_do_not_leave_it_and_the_later_run_starts_when_it_moves():
    t = at_alpha()
    for _ in range(3):
        t.at += timedelta(seconds=5)
        t.emit(0, here=offset(ALPHA, east_m=140))
    parked = t.dwell(60).positions[-1].time
    m = machine(t.drive(east_m=10000).dwell(60))
    trips, _, excursions = m.take()
    assert excursions == []
    assert [(x["reason"], parse_time(x["started_at"])) for x in trips] == [("arrived", parked + timedelta(seconds=7.5))]


def test_leaving_and_coming_back_before_travelling_far_is_an_excursion_not_a_trip():
    m = machine(at_alpha().drive(east_m=400).drive(east_m=-400).dwell(60))
    trips, _, excursions = m.take()
    assert trips == []
    assert [(x["zone"], x["returned_at"] is not None) for x in excursions] == [("Alpha Stage", True)]
    assert 600 <= excursions[0]["distance_m"] <= 900
    assert m.state is State.AT_TERMINUS


def test_a_candidate_that_does_not_travel_far_within_the_window_is_an_excursion_and_the_state_unknown():
    m = machine(at_alpha().drive(east_m=300).dwell(700))
    trips, _, excursions = m.take()
    assert trips == [] and [x["returned_at"] for x in excursions] == [None]
    assert m.state is State.UNKNOWN


def test_a_trip_back_into_its_origin_is_partial_returned_to_origin():
    m = machine(at_alpha().drive(east_m=3000).drive(east_m=-3000).dwell(60))
    trips, _, _ = m.take()
    assert [(x["status"], x["reason"], x["reasons"], x["end_zone"]) for x in trips] == [
        ("short", "returned_to_origin", ["returned_to_origin"], "Alpha Stage")
    ]


def test_a_trip_open_past_the_timeout_closes_as_timeout_and_the_state_is_unknown():
    m = machine(at_alpha().drive(east_m=3000).dwell(400), MachineConfig(timeout_fallback_s=600))
    trips, _, _ = m.take()
    assert [(x["reason"], x["end_zone"]) for x in trips] == [("timeout", None)]
    assert m.state is State.UNKNOWN


def test_a_gap_in_the_data_closes_the_trip_at_its_last_ping():
    t = at_alpha().drive(east_m=3000)
    last = t.positions[-1].time
    m = machine(t.gap(2000).drive(east_m=500))
    trips, _, _ = m.take()
    assert [(x["reason"], parse_time(x["ended_at"])) for x in trips] == [("gap", last)]
    assert m.state is State.UNKNOWN


def test_an_open_trip_is_taken_live_and_a_stage_on_the_way_is_recorded():
    m = machine(at_alpha().drive(east_m=6000))
    trips, events, _ = m.take()
    assert [(x["status"], x["via"]) for x in trips] == [("live", ["Alpha Stage", "Mid"])]
    assert events == []


def test_a_zone_change_needs_the_agreeing_pings_and_takes_the_first_ones_odometer():
    zone = Zone("Z", ALPHA[0], ALPHA[1], 100, True)
    out = offset(ALPHA, east_m=500)
    tracker = ZoneTracker(2)
    pings = Track(here=out).dwell(10).jump_to(ALPHA).dwell(10).positions
    pings = [replace(p, can_odometer_m=1000 + i) for i, p in enumerate(pings)]
    seen = [tracker.see(p, zone if p.lat == ALPHA[0] and p.lon == ALPHA[1] else None) for p in pings]
    assert seen[:3] == [None, None, None]
    change = seen[3]
    assert change and change.zone == zone and change.odometer_m == pings[2].can_odometer_m
    assert change.time == pings[1].time + (pings[2].time - pings[1].time) / 2


def a_day() -> Track:
    """An excursion, a run out and back to the origin, a stray ping, a run to Bravo, and a run left open."""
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


def stored(state: dict) -> dict:
    return json.loads(json.dumps(state))


def test_a_machine_stopped_at_any_ping_and_restored_from_its_state_ends_the_day_the_same():
    positions = a_day().positions
    whole = run(None, positions, zones())
    assert [x.get("reason") for x in whole.trips] == ["returned_to_origin", "arrived", None]
    assert len(whole.excursions) == 1
    for k in range(1, len(positions)):
        first = run(None, positions[:k], zones())
        cursor = (first.cursor_time, first.cursor_seq)
        rest = run(stored(first.state), positions[k:], zones(), cursor=cursor)
        assert rest.reset is None
        closed = [t for t in first.trips if t["status"] != "live"]
        assert closed + rest.trips == whole.trips, k
        assert first.events + rest.events == whole.events, k
        assert first.excursions + rest.excursions == whole.excursions, k
        assert (rest.cursor_time, rest.cursor_seq, rest.state) == (whole.cursor_time, whole.cursor_seq, whole.state)


def test_a_version_1_state_starts_the_machine_fresh_and_says_why():
    batch = run({"schema": 1, "trip": None}, at_alpha().positions, zones())
    assert batch.reset == "unknown_schema"
    assert batch.state["schema"] == engine.STATE_SCHEMA and batch.state["state"] == "at_terminus"


@pytest.mark.parametrize(
    "broken",
    [
        {"state": "en_route", "trip": None},
        {"state": "at_terminus", "zone": None},
        {"state": "flying"},
        {"last": {"time": "2026-11-02T05:00:00"}},
    ],
)
def test_a_state_the_machine_cannot_read_starts_it_fresh_and_says_why(broken):
    good = stored(run(None, at_alpha().drive(east_m=3000).positions, zones()).state)
    batch = run(good | broken, at_alpha().positions, zones())
    assert batch.reset == "state_invalid"
    assert batch.trips == [] and batch.state["state"] == "at_terminus"


def test_run_moves_the_cursor_over_every_position_even_one_it_rejects():
    positions = at_alpha().positions
    last = replace(positions[-1], time=positions[-1].time + timedelta(seconds=5), seq=positions[-1].seq + 1, sats=0)
    batch = run(None, [*positions, last], zones())
    assert (batch.cursor_time, batch.cursor_seq) == (last.time, last.seq)


def test_a_batch_ends_once_it_holds_the_most_closes_and_excursions_engine_apply_takes(monkeypatch):
    monkeypatch.setattr(engine, "MAX_CLOSES", 2)
    positions = a_day().positions
    first = run(None, positions, zones())
    assert [x["reason"] for x in first.trips] == ["returned_to_origin"] and len(first.excursions) == 1
    rest = [p for p in positions if (p.time, p.seq) > (first.cursor_time, first.cursor_seq)]
    second = run(stored(first.state), rest, zones(), cursor=(first.cursor_time, first.cursor_seq))
    assert [x.get("reason") for x in second.trips] == ["arrived", None]


def test_cut_closes_the_open_trip_at_its_last_ping_and_a_candidate_as_an_excursion():
    t = at_alpha().drive(east_m=3000)
    trips, excursions = cut(run(None, t.positions, zones()).state)
    assert [(x["reason"], parse_time(x["ended_at"])) for x in trips] == [("gap", t.positions[-1].time)]
    assert excursions == []
    trips, excursions = cut(run(None, at_alpha().drive(east_m=300).positions, zones()).state)
    assert trips == [] and [x["returned_at"] for x in excursions] == [None]
    assert cut(None) == ([], [])


def test_the_active_thresholds_row_sets_every_setting_with_its_type():
    row = {
        "version": 7,
        "zone_debounce_pings": 3,
        "stopped_below_kmh": 4,
        "first_checkpoint_window_s": 900,
        "confirm_travel_m": Decimal("1500"),
        "timeout_fallback_s": 7200,
        "min_sats": 5,
        "max_hdop": Decimal("2.5"),
        "jump_kmh": Decimal("160"),
        "jump_min_m": 250,
        "max_gap_s": 1200,
        "stop_min_s": 30,
        "checkpoint_radius_m": 100,
    }
    config = MachineConfig.from_thresholds(row)
    assert config == MachineConfig(3, 4, 900, 1500, 7200, 5, 2.5, 160, 250, 1200, 30)
    assert isinstance(config.max_hdop, float) and isinstance(config.zone_debounce_pings, int)
    assert MachineConfig.from_thresholds(row | {"max_hdop": None}).max_hdop is None
    fractions = MachineConfig.from_thresholds(row | {"confirm_travel_m": Decimal("1500.5"), "jump_min_m": 0.5})
    assert (fractions.confirm_travel_m, fractions.jump_min_m) == (1500.5, 0.5)
    with pytest.raises(KeyError):
        MachineConfig.from_thresholds({k: v for k, v in row.items() if k != "stop_min_s"})
