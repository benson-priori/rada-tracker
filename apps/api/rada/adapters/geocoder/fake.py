from typing import Literal

from rada.adapters.errors import HealthResult
from rada.adapters.geocoder.port import (
    GeocoderIndeterminate,
    GeocoderPermanent,
    GeocoderTemporary,
    Place,
    PlaceKind,
    cache_key,
    nothing,
    validate_coords,
)

FailureKind = Literal["temporary", "permanent", "indeterminate"]
_FAILURES = {"temporary": GeocoderTemporary, "permanent": GeocoderPermanent, "indeterminate": GeocoderIndeterminate}


class FakeGeocoder:
    name = "fake"

    def __init__(self, grid_degrees: float = 0.01):
        self.grid_degrees = grid_degrees
        self.known: dict[str, Place] = {}
        self.empty: set[str] = set()
        self.calls: list[tuple[float, float]] = []
        self.healthy = True
        self._failures: list[FailureKind] = []

    def add(self, lat: float, lon: float, name: str, kind: PlaceKind = "stage") -> Place:
        place = Place(name, kind, self.name)
        self.known[cache_key(lat, lon)] = place
        return place

    def nothing_at(self, lat: float, lon: float) -> None:
        self.empty.add(cache_key(lat, lon))

    def fail_next(self, kind: FailureKind, times: int = 1) -> None:
        self._failures.extend([kind] * times)

    async def reverse(self, lat: float, lon: float) -> Place:
        lat, lon = validate_coords(lat, lon)
        if self._failures:
            kind = self._failures.pop(0)
            raise _FAILURES[kind](f"fake_{kind}", f"fake {kind} failure")
        self.calls.append((lat, lon))
        key = cache_key(lat, lon)
        if key in self.known:
            return self.known[key]
        if key in self.empty:
            return nothing(self.name)
        row = int((lat + 90.0) / self.grid_degrees)
        col = int((lon + 180.0) / self.grid_degrees)
        return Place(f"Grid R{row:05d} C{col:05d}", "area", self.name)

    async def healthcheck(self) -> HealthResult:
        return HealthResult(self.healthy, self.name, "" if self.healthy else "forced unhealthy", 0)
