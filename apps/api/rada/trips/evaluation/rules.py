"""The engines a comparison replays: the one in force on the stored thresholds, and a candidate with a few of them
changed. `radactl trips compare` tries numbers from its flags; the nightly rules preview takes them from the proposal
in force (`trips.rules_proposals`), so both build the candidate the same way."""

from collections.abc import Mapping
from dataclasses import fields, replace
from typing import Any

from rada.trips.engines import V2, V3, TripEngine, noise
from rada.trips.machine import MachineConfig
from rada.trips.outings import NoiseConfig

STAY = ("arrive_min_stay_s", "arrive_stay_m", "stage_min_stay_s", "stage_queue_ratio", "stage_turn_m")
OWN = ("loop_max_m", "loop_merge_s", "park_radius_m", "edge_m", "stage_hop_m")
CHECKPOINTS = ("checkpoint_line_s", "last_checkpoint_on_arrival")
RETURNS = ("return_complete_m", "detour_ratio", "turn_reach_m")
TRIED = OWN + STAY + CHECKPOINTS + RETURNS


def configs(
    row: Mapping[str, Any],
    loop_max_m: float | None = None,
    loop_merge_s: float | None = None,
    arrive_min_stay_s: float | None = None,
    arrive_stay_m: float | None = None,
    park_radius_m: float | None = None,
    edge_m: float | None = None,
    stage_min_stay_s: float | None = None,
    stage_hop_m: float | None = None,
    stage_queue_ratio: float | None = None,
    stage_turn_m: float | None = None,
    checkpoint_line_s: float | None = None,
    last_checkpoint_on_arrival: float | None = None,
    return_complete_m: float | None = None,
    detour_ratio: float | None = None,
    turn_reach_m: float | None = None,
) -> tuple[MachineConfig, NoiseConfig]:
    """The engine in force and the candidate on the same thresholds, so only the engine differs, and the stay when one
    is tried. A threshold engine 3 adds that the row does not carry yet keeps its seed, which is what the staff panel
    will start from."""
    base = MachineConfig.from_thresholds(row)
    chosen = {name: float(row[name]) for name in OWN if row.get(name) is not None}
    flags = zip(OWN, (loop_max_m, loop_merge_s, park_radius_m, edge_m, stage_hop_m), strict=True)
    chosen |= {name: v for name, v in flags if v is not None}
    stays = (arrive_min_stay_s, arrive_stay_m, stage_min_stay_s, stage_queue_ratio, stage_turn_m)
    tried: dict[str, Any] = {n: v for n, v in zip(STAY, stays, strict=True) if v is not None}
    if checkpoint_line_s is not None:
        tried["checkpoint_line_s"] = checkpoint_line_s
    if last_checkpoint_on_arrival is not None:
        tried["last_checkpoint_on_arrival"] = bool(last_checkpoint_on_arrival)
    if return_complete_m is not None:
        tried["return_complete_m"] = return_complete_m
    if detour_ratio is not None:
        tried["detour_ratio"] = detour_ratio
    if turn_reach_m is not None:
        tried["turn_reach_m"] = turn_reach_m
    return base, replace(noise(replace(base, **tried)), **chosen)


def in_force_engine(engine: int, row: Mapping[str, Any]) -> TripEngine:
    """The engine in force on the stored thresholds, built the way a candidate is with nothing changed, so a replay of
    it and of a candidate on the same zones differ only by what the candidate changes."""
    return candidate_engine(engine, configs(row)[1])


def candidate_engine(engine: int, candidate: NoiseConfig) -> TripEngine:
    """Engine 3 on the candidate, or engine 2 on the candidate's own engine 2 thresholds, the stay tried among them."""
    if engine == 3:
        return V3(candidate)
    return V2(MachineConfig(**{f.name: getattr(candidate, f.name) for f in fields(MachineConfig)}))
