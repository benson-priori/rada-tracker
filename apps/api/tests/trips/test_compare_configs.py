"""The compare tool's thresholds: only the engine differs, unless a run asks to try other numbers."""

from dataclasses import fields

from rada.ops.trips_compare_cli import configs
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
