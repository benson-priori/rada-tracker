"""The engines a comparison replays: the one in force on the stored thresholds, and a candidate with a few of them
changed. `radactl trips compare` tries numbers from its flags; the nightly rules preview takes them from the proposal
in force (`trips.rules_proposals`), so both build the candidate the same way."""

import json
from collections.abc import Mapping
from dataclasses import dataclass, fields, replace
from typing import Any

from rada.trips.engines import V2, V3, TripEngine, WithTermini, noise
from rada.trips.machine import MachineConfig
from rada.trips.outings import NoiseConfig
from rada.trips.zones import Zone

STAY = ("arrive_min_stay_s", "arrive_stay_m", "stage_min_stay_s", "stage_queue_ratio", "stage_turn_m")
OWN = ("loop_max_m", "loop_merge_s", "park_radius_m", "edge_m", "stage_hop_m")
CHECKPOINTS = ("checkpoint_line_s", "last_checkpoint_on_arrival")
RETURNS = ("return_complete_m", "detour_ratio", "turn_reach_m", "late_arrival_m", "route_span_ratio")
NIGHT = ("overnight_park_s", "overnight_start_m", "night_arrival")
TRIED = OWN + STAY + CHECKPOINTS + RETURNS + NIGHT
FLAGS = frozenset(f.name for f in fields(MachineConfig) if f.type in (bool, "bool"))
"""Rules that are on or off, which a proposal stores as numbers like every other threshold."""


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
    late_arrival_m: float | None = None,
    route_span_ratio: float | None = None,
    overnight_park_s: float | None = None,
    overnight_start_m: float | None = None,
    night_arrival: float | None = None,
) -> tuple[MachineConfig, NoiseConfig]:
    """The engine in force and the candidate on the same thresholds, so only the engine differs, and the stay when one
    is tried. A threshold engine 3 adds that the row does not carry yet keeps its seed, which is what the staff panel
    will start from."""
    base = MachineConfig.from_thresholds(row)
    chosen = {name: float(row[name]) for name in OWN if row.get(name) is not None}
    flags = zip(OWN, (loop_max_m, loop_merge_s, park_radius_m, edge_m, stage_hop_m), strict=True)
    chosen |= {name: v for name, v in flags if v is not None}
    stays = (arrive_min_stay_s, arrive_stay_m, stage_min_stay_s, stage_queue_ratio, stage_turn_m)
    rules = (
        checkpoint_line_s,
        last_checkpoint_on_arrival,
        return_complete_m,
        detour_ratio,
        turn_reach_m,
        late_arrival_m,
        route_span_ratio,
        overnight_park_s,
        overnight_start_m,
        night_arrival,
    )
    tried: dict[str, Any] = {n: v for n, v in zip(STAY, stays, strict=True) if v is not None}
    tried |= _typed({n: v for n, v in zip(CHECKPOINTS + RETURNS + NIGHT, rules, strict=True) if v is not None})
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


@dataclass(frozen=True, slots=True)
class Proposal:
    """The rules on offer: an engine and the thresholds it changes on top of the version in force."""

    version: int
    engine_version: int
    overrides: Mapping[str, float]

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> "Proposal":
        raw = row["overrides"]
        overrides = json.loads(raw) if isinstance(raw, str) else dict(raw)
        unknown = set(overrides) - set(TRIED)
        if unknown:
            raise ValueError(f"proposal_invalid: {sorted(unknown)}")
        return cls(row["version"], row["engine_version"], {k: float(v) for k, v in overrides.items()})

    def engine(self, thresholds: Mapping[str, Any]) -> TripEngine:
        """The proposal on the stored thresholds, built the way the preview's side in force is."""
        return self.on(configs(thresholds)[1])

    def on(self, config: NoiseConfig) -> TripEngine:
        """The proposal's engine on `config` with the proposal's changes, so it differs from `config` only by them."""
        return candidate_engine(self.engine_version, replace(config, **_typed(self.overrides)))


@dataclass(frozen=True, slots=True)
class Adoption:
    """A proposal a fleet adopted, with the termini it adds for that fleet."""

    proposal: Proposal
    termini: tuple[Zone, ...]

    @property
    def engine_version(self) -> int:
        return self.proposal.engine_version

    def engine(self, config: NoiseConfig) -> TripEngine:
        """The proposal's engine on the thresholds in force, seeing its termini beside the zones in force."""
        built = self.proposal.on(config)
        return WithTermini(built, self.termini) if self.termini else built


def _typed(values: Mapping[str, float]) -> dict[str, Any]:
    """Thresholds as the engine takes them: a rule that is on or off as a flag."""
    return {k: bool(v) if k in FLAGS else v for k, v in values.items()}
