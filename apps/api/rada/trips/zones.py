import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any

from rada.core.geo import Disc, on_earth
from rada.trips.routes import Route


class ZoneKind(StrEnum):
    """What a zone is for. A terminus or stage is where a trip starts and ends; a night spot is where a vehicle
    sleeps; a garage, car wash or fuel stop is a service place, and a run to one is noise, never a trip."""

    TERMINUS = "terminus"
    STAGE = "stage"
    NIGHT = "night"
    GARAGE = "garage"
    CAR_WASH = "car_wash"
    FUEL = "fuel"


SERVICE_KINDS = frozenset({ZoneKind.GARAGE, ZoneKind.CAR_WASH, ZoneKind.FUEL})
"""The kinds a visit to which is a noise run of that kind, not a trip."""


@dataclass(frozen=True, slots=True)
class Zone:
    name: str
    lat: float
    lon: float
    radius_m: int
    main: bool
    kind: str = ""
    """Left empty by a caller that does not know it yet: `main` then says terminus, and anything else is a stage."""
    disc: Disc = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not self.name or not on_earth(self.lat, self.lon) or self.radius_m <= 0:
            raise ValueError("zone_invalid")
        kind = self.kind or (ZoneKind.TERMINUS if self.main else ZoneKind.STAGE)
        object.__setattr__(self, "kind", ZoneKind(kind).value)
        object.__setattr__(self, "disc", Disc.around(self.lat, self.lon, self.radius_m))

    @property
    def service(self) -> bool:
        return self.kind in SERVICE_KINDS


@dataclass(frozen=True, slots=True)
class ZoneSet:
    version: int
    zones: tuple[Zone, ...]
    routes: tuple[Route, ...] = ()

    @classmethod
    def empty(cls) -> "ZoneSet":
        return cls(0, ())

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> "ZoneSet":
        """A set as `fleet.zone_set_for_engine` reads it, whichever way the driver hands back its JSON."""
        zones, routes = (json.loads(row[k]) if isinstance(row[k], str) else row[k] for k in ("zones", "routes"))
        return cls.from_engine_row(row["version"], zones, routes)

    @classmethod
    def from_engine_row(
        cls, version: int, zones: Iterable[Mapping[str, object]], routes: Iterable[Mapping[str, Any]] = ()
    ) -> "ZoneSet":
        rows = tuple(zones)
        names = {str(z["id"]): str(z["name"]) for z in rows if "id" in z}
        return cls(
            version,
            tuple(
                Zone(
                    str(z["name"]),
                    float(z["lat"]),
                    float(z["lon"]),
                    int(z["radius_m"]),
                    bool(z["main"]),
                    str(z.get("kind") or ""),
                )
                for z in rows
            ),
            tuple(Route.from_engine(r, names) for r in routes),
        )

    def with_termini(self, termini: Iterable[Zone]) -> "ZoneSet":
        """This set with `termini` as its termini besides its own: a zone of the same name is replaced, any other is
        added, and each is main. The version stays, so the result is a view for a replay, never a set to save."""
        added = {z.name: replace(z, main=True) for z in termini}
        if not added:
            return self
        kept = tuple(z for z in self.zones if z.name not in added)
        return replace(self, zones=kept + tuple(added.values()))

    def routes_from(self, origin: str | None) -> tuple[Route, ...]:
        return tuple(r for r in self.routes if r.origin == origin)

    def locate(self, lat: float, lon: float) -> Zone | None:
        """Nearest centre; a tie goes to the smaller zone, then the name, as in `fleet.zone_at`. A zone whose disc
        refuses the point by its latitude or longitude alone is not measured, so a position costs one measure per
        zone near it, not per zone of the set."""
        best: tuple[float, int, str, Zone] | None = None
        for zone in self.zones:
            d = zone.disc.reach(lat, lon)
            if d is not None and (best is None or (d, zone.radius_m, zone.name) < best[:3]):
                best = (d, zone.radius_m, zone.name, zone)
        return best[3] if best else None

    def kind_of(self, name: str | None) -> str:
        """The kind of the zone called `name`, or empty when the set has no such zone: a zone can leave the set
        between the departure that named it and the arrival that asks."""
        return next((z.kind for z in self.zones if z.name == name), "")

    def serves(self, name: str | None) -> bool:
        return self.kind_of(name) in SERVICE_KINDS

    def is_terminus(self, name: str) -> bool:
        has_main = any(z.main for z in self.zones)
        return not has_main or any(z.main and z.name == name for z in self.zones)
