from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from rada.core.geo import distance_m

METRES_PER_DEGREE_LAT = 111000.0


@dataclass(frozen=True, slots=True)
class Zone:
    name: str
    lat: float
    lon: float
    radius_m: int
    main: bool

    def __post_init__(self) -> None:
        if not self.name or not -90 <= self.lat <= 90 or not -180 <= self.lon <= 180 or self.radius_m <= 0:
            raise ValueError("zone_invalid")

    def distance_to(self, lat: float, lon: float) -> float:
        return distance_m(self.lat, self.lon, lat, lon)


@dataclass(frozen=True, slots=True)
class ZoneSet:
    version: int
    zones: tuple[Zone, ...]

    @classmethod
    def empty(cls) -> "ZoneSet":
        return cls(0, ())

    @classmethod
    def from_engine_row(cls, version: int, zones: Iterable[Mapping[str, object]]) -> "ZoneSet":
        return cls(
            version,
            tuple(
                Zone(str(z["name"]), float(z["lat"]), float(z["lon"]), int(z["radius_m"]), bool(z["main"]))
                for z in zones
            ),
        )

    def locate(self, lat: float, lon: float) -> Zone | None:
        """Nearest centre; a tie goes to the smaller zone, then the name, as in `fleet.zone_at`."""
        best: tuple[float, int, str, Zone] | None = None
        for zone in self.zones:
            if abs(zone.lat - lat) * METRES_PER_DEGREE_LAT > zone.radius_m + 11:
                continue
            d = zone.distance_to(lat, lon)
            if d <= zone.radius_m and (best is None or (d, zone.radius_m, zone.name) < best[:3]):
                best = (d, zone.radius_m, zone.name, zone)
        return best[3] if best else None

    def is_terminus(self, name: str) -> bool:
        has_main = any(z.main for z in self.zones)
        return not has_main or any(z.main and z.name == name for z in self.zones)
