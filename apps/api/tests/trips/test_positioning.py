"""Yard moves: a matatu that leaves its terminus at night, drives a few kilometres to where it parks and stands there
until the timeout fallback notices. Version 3 with `park_radius_m` set ends such a run when it stopped; one that never
went beyond the radius is a positioning noise run, never a trip, and a longer one is a trip that ended at the park.
With the radius at 0, or on version 2, the run times out exactly as before."""

from dataclasses import fields
from datetime import timedelta
from decimal import Decimal

import pytest

from rada.core.geo import distance_m
from rada.trips.engines import V2, TripEngine
from rada.trips.events import CloseReason, NoiseKind
from rada.trips.machine import MachineConfig
from rada.trips.outings import LOOP_MAX_M, LOOP_MERGE_S, PARK_STAY_M, SERVICE_DWELL_S, NoiseConfig
from rada.trips.positions import Position
from rada.trips.trip import iso, parse_time
from tests.trips.scenarios.cbd import Outcome, stage_zones, through, v3
from tests.trips.tracks import Track

PARK_RADIUS_M = 4000
TIMEOUT_S = MachineConfig().timeout_fallback_s


def parked_after(north_m: float, stand_s: float = TIMEOUT_S + 1800) -> Track:
    """Out of the CBD stage `north_m` metres, away from every zone, then standing there past the timeout."""
    return Track().dwell(300).drive(north_m=north_m).dwell(stand_s, step_s=60)


def stopped_at(track: Track) -> str:
    """When the vehicle reached where it ends: the first of the last fixes all within `PARK_STAY_M` of it."""
    last, at = track.positions[-1], track.positions[-1].time
    for p in reversed(track.positions):
        if distance_m(p.lat, p.lon, last.lat, last.lon) > PARK_STAY_M:
            break
        at = p.time
    return iso(at)


def parked_near(at: str, track: Track) -> bool:
    """Within the last `PARK_STAY_M` of the drive, which at 40 km/h is a few fixes, after `stopped_at`."""
    gap = (parse_time(at) - parse_time(stopped_at(track))).total_seconds()
    return 0 <= gap <= PARK_STAY_M / (40 / 3.6)


def yard() -> TripEngine:
    return v3(park_radius_m=PARK_RADIUS_M)


def test_a_short_move_to_where_the_vehicle_parks_is_a_yard_move_that_ends_when_it_stopped():
    track = parked_after(3000)
    out = through(yard(), track.positions, stage_zones())
    assert out.trips == [], "a yard move is never a trip"
    [run] = out.noise
    assert (run["kind"], run["zone"], run["loops"]) == (NoiseKind.POSITIONING.value, "CBD Stage", 1)
    assert parked_near(run["returned_at"], track), "it ends when the vehicle stopped, not at the timeout"
    assert 2700 <= run["distance_m"] <= 3000, "measured from where it left the stage zone"


def test_a_speed_blip_while_parked_does_not_move_when_the_vehicle_parked():
    track = parked_after(3000, stand_s=TIMEOUT_S - 1800)
    track.at += timedelta(seconds=60)
    track.emit(30)
    track.dwell(3600, step_s=60)
    [run] = through(yard(), track.positions, stage_zones()).noise
    assert run["kind"] == NoiseKind.POSITIONING.value
    assert parked_near(run["returned_at"], track), "only positions say when it parked, never one fix's speed"


def test_a_long_run_home_that_times_out_parked_is_a_trip_that_ended_at_the_park():
    track = parked_after(6000)
    out = through(yard(), track.positions, stage_zones())
    assert out.noise == []
    [trip] = out.trips
    assert trip["reason"] == CloseReason.TIMEOUT.value
    assert parked_near(trip["ended_at"], track), "the trip ended at the park, hours before the fallback"


def test_with_the_radius_at_0_a_parked_run_times_out_as_before():
    track = parked_after(3000)
    off = through(v3(), track.positions, stage_zones())
    on_v2 = through(V2(MachineConfig()), track.positions, stage_zones())
    assert off.noise == [] and off.trips == on_v2.trips
    [trip] = off.trips
    assert trip["reason"] == CloseReason.TIMEOUT.value
    assert trip["ended_at"] > stopped_at(track), "today's run ends at the fix that showed the timeout"


def test_version_2_never_makes_a_yard_move_even_on_thresholds_that_carry_a_radius():
    track = parked_after(3000)
    carried = through(V2(NoiseConfig(park_radius_m=PARK_RADIUS_M)), track.positions, stage_zones())
    assert carried == through(V2(MachineConfig()), track.positions, stage_zones())
    assert [t["reason"] for t in carried.trips] == [CloseReason.TIMEOUT.value]


def test_a_vehicle_still_moving_when_the_fallback_fires_times_out_as_before():
    track = Track().dwell(300).drive(north_m=3000).dwell(TIMEOUT_S - 600, step_s=60).drive(north_m=2000, kmh=10)
    out = through(yard(), track.positions, stage_zones())
    assert out.noise == []
    [trip] = out.trips
    assert trip["reason"] == CloseReason.TIMEOUT.value
    started = track.positions[0].time
    assert trip["ended_at"] > iso(started + timedelta(seconds=TIMEOUT_S)), "it ends at the fix that showed it"


def test_the_standing_start_survives_a_batch_boundary():
    track = parked_after(3000)
    whole = through(yard(), track.positions, stage_zones())
    cut_at = next(i for i, p in enumerate(track.positions) if p.time > track.positions[0].time + timedelta(hours=1))
    assert in_two(track.positions[:cut_at], track.positions[cut_at:]) == whole


def in_two(before: list[Position], after: list[Position]) -> Outcome:
    """The same positions in two batches, the state between them stored and read back as the worker does."""
    first = yard().run(None, before, stage_zones())
    engine = yard()
    second = engine.run(first.state, after, stage_zones())
    closed, still_out = engine.cut(second.state)
    trips = [t for t in first.trips + second.trips if t["status"] != "live"] + closed
    return Outcome(sorted(trips, key=lambda t: t["started_at"]), first.excursions + second.excursions + still_out)


ROW = {f.name: getattr(MachineConfig(), f.name) for f in fields(MachineConfig)}


def test_version_3_reads_its_own_settings_from_the_thresholds_row():
    row = ROW | {"loop_max_m": Decimal("700"), "loop_merge_s": 600, "park_radius_m": Decimal("4000")}
    config = NoiseConfig.from_thresholds(row)
    assert (config.loop_max_m, config.loop_merge_s, config.park_radius_m) == (700.0, 600.0, 4000.0)
    assert config.service_dwell_s == SERVICE_DWELL_S, "a setting the row has no column for keeps its seed"
    assert MachineConfig.from_thresholds(row) == MachineConfig(), "version 2 ignores version 3's columns"


def test_a_row_without_a_version_3_column_fails_loudly():
    with pytest.raises(KeyError):
        NoiseConfig.from_thresholds(ROW | {"loop_max_m": LOOP_MAX_M, "loop_merge_s": LOOP_MERGE_S})


def test_with_yard_moves_off_the_stored_state_is_the_one_written_before_they_existed():
    positions = parked_after(3000, stand_s=1200).positions
    assert "park" not in v3().run(None, positions, stage_zones()).state
    track = parked_after(3000, stand_s=1200)
    assert parked_near(yard().run(None, track.positions, stage_zones()).state["park"][0], track)
