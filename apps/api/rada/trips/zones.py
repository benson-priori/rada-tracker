from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from rada.core.geo import Disc, on_earth
from rada.trips.routes import Route


@dataclass(frozen=True, slots=True)
class Zone:
    name: str
    lat: float
    lon: float
    radius_m: int
    main: bool
    disc: Disc = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not self.name or not on_earth(self.lat, self.lon) or self.radius_m <= 0:
            raise ValueError("zone_invalid")
        object.__setattr__(self, "disc", Disc.around(self.lat, self.lon, self.radius_m))


@dataclass(frozen=True, slots=True)
class ZoneSet:
    version: int
    zones: tuple[Zone, ...]
    routes: tuple[Route, ...] = ()

    @classmethod
    def empty(cls) -> "ZoneSet":
        return cls(0, ())

    @classmethod
    def from_engine_row(
        cls, version: int, zones: Iterable[Mapping[str, object]], routes: Iterable[Mapping[str, Any]] = ()
    ) -> "ZoneSet":
        rows = tuple(zones)
        names = {str(z["id"]): str(z["name"]) for z in rows if "id" in z}
        return cls(
            version,
            tuple(
                Zone(str(z["name"]), float(z["lat"]), float(z["lon"]), int(z["radius_m"]), bool(z["main"]))
                for z in rows
            ),
            tuple(Route.from_engine(r, names) for r in routes),
        )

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

    def is_terminus(self, name: str) -> bool:
        has_main = any(z.main for z in self.zones)
        return not has_main or any(z.main and z.name == name for z in self.zones)
