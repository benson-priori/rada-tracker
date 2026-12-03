"""The compare tool's thresholds: only the engine differs, unless a run asks to try other numbers."""

from dataclasses import fields

from rada.ops.trips_compare_cli import candidate_engine, configs
from rada.trips.engines import V2, V3
from rada.trips.machine import MachineConfig
from rada.trips.outings import LOOP_MAX_M, LOOP_MERGE_S, NoiseConfig


def thresholds(**stored: float | None) -> dict:
    return {**{f.name: getattr(MachineConfig(), f.name) for f in fields(MachineConfig)}, **stored}


def test_engine_three_runs_on_engine_twos_thresholds_and_its_own_seeds():
    base, candidate = configs(thresholds(jump_min_m=250.0), None, None)
    assert isinstance(candidate, NoiseConfig)
    assert [getattr(candidate, f.name) for f in fields(MachineConfig)] == [
        getattr(base, f.name) for f in fields(MachineConfig)
    ]
    assert candidate.jump_min_m == 250.0
    assert (candidate.loop_max_m, candidate.loop_merge_s) == (LOOP_MAX_M, LOOP_MERGE_S)


def test_a_threshold_the_row_leaves_empty_keeps_its_seed():
    _, candidate = configs(thresholds(loop_max_m=None, loop_merge_s=None), None, None)
    assert (candidate.loop_max_m, candidate.loop_merge_s) == (LOOP_MAX_M, LOOP_MERGE_S)


def test_the_row_then_the_flags_decide_the_loop_numbers():
    _, stored = configs(thresholds(loop_max_m=700, loop_merge_s=600), None, None)
    assert (stored.loop_max_m, stored.loop_merge_s) == (700.0, 600.0)
    _, tried = configs(thresholds(loop_max_m=700, loop_merge_s=600), 900.0, 300.0)
    assert (tried.loop_max_m, tried.loop_merge_s) == (900.0, 300.0)


def test_a_stay_tried_reaches_only_the_candidate_and_engine_2_can_try_it_alone():
    base, candidate = configs(thresholds(), None, None, 45.0, 30.0)
    assert (base.arrive_min_stay_s, candidate.arrive_min_stay_s, candidate.arrive_stay_m) == (0, 45.0, 30.0)
    alone = candidate_engine(2, candidate)
    assert isinstance(alone, V2) and type(alone.config) is MachineConfig
    assert (alone.config.arrive_min_stay_s, alone.config.arrive_stay_m) == (45.0, 30.0)
    assert isinstance(candidate_engine(3, candidate), V3)
    _, untried = configs(thresholds(arrive_min_stay_s=60, arrive_stay_m=40), None, None)
    assert (untried.arrive_min_stay_s, untried.arrive_stay_m) == (60.0, 40.0)


def test_the_park_radius_comes_from_the_row_then_the_flag_and_reaches_engine_3_alone():
    base, stored = configs(thresholds(park_radius_m=3000), None, None)
    assert stored.park_radius_m == 3000.0 and not hasattr(base, "park_radius_m")
    _, tried = configs(thresholds(park_radius_m=3000), None, None, park_radius_m=4000.0)
    assert tried.park_radius_m == 4000.0
    _, off = configs(thresholds(), None, None)
    assert off.park_radius_m == 0.0


def test_the_edge_band_comes_from_the_row_then_the_flag_and_reaches_engine_3_alone():
    base, stored = configs(thresholds(edge_m=120), None, None)
    assert stored.edge_m == 120.0 and not hasattr(base, "edge_m")
    _, tried = configs(thresholds(edge_m=120), None, None, edge_m=150.0)
    assert tried.edge_m == 150.0
    _, off = configs(thresholds(), None, None)
    assert off.edge_m == 0.0
