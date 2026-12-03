"""The names passengers use for stages, as Rada staff approved them (`fleet.named_stages`), read once per automatic
zone run so every fleet's zone at an approved stage takes its name (`rada.trips.naming`, first hint).

A place takes the name of the stage whose radius holds it; where two do, the nearer centre wins, so a small stage
inside a large one keeps its own name."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from rada.core.geo import distance_m


@dataclass(frozen=True, slots=True)
class ApprovedStage:
    name: str
    lat: float
    lon: float
    radius_m: int


@dataclass(frozen=True, slots=True)
class PassengerNames:
    stages: tuple[ApprovedStage, ...] = ()

    @classmethod
    def from_rows(cls, rows: Iterable[Mapping[str, Any]]) -> "PassengerNames":
        return cls(tuple(ApprovedStage(r["name"], r["lat"], r["lon"], r["radius_m"]) for r in rows))

    def covering(self, lat: float, lon: float) -> str:
        """The name of the nearest approved stage whose radius holds the point, or "" when none does."""
        inside = [(d, s.name) for s in self.stages if (d := distance_m(s.lat, s.lon, lat, lon)) <= s.radius_m]
        return min(inside)[1] if inside else ""
