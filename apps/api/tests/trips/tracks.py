from datetime import UTC, datetime, timedelta
from math import ceil, cos, hypot, radians

from rada.trips.positions import Position
from rada.trips.zones import Zone, ZoneSet

METRES_PER_DEGREE = 111194.93
BASE = (-1.2800, 36.8200)
T0 = datetime(2026, 10, 20, 5, 0, tzinfo=UTC)


def offset(origin: tuple[float, float], east_m: float = 0.0, north_m: float = 0.0) -> tuple[float, float]:
    return (
        origin[0] + north_m / METRES_PER_DEGREE,
        origin[1] + east_m / (METRES_PER_DEGREE * cos(radians(origin[0]))),
    )


ALPHA = BASE
MID = offset(BASE, east_m=5000)
BRAVO = offset(BASE, east_m=10000)


def zones(version: int = 1, main: bool = True, radius_m: int = 100) -> ZoneSet:
    return ZoneSet(
        version,
        (
            Zone("Alpha Stage", ALPHA[0], ALPHA[1], radius_m, main),
            Zone("Mid", MID[0], MID[1], radius_m, False),
            Zone("Bravo Terminus", BRAVO[0], BRAVO[1], radius_m, main),
        ),
    )


class Track:
    def __init__(self, at: datetime = T0, here: tuple[float, float] = BASE, step_s: int = 5) -> None:
        self.at = at
        self.here = here
        self.step_s = step_s
        self.seq = 0
        self.positions: list[Position] = []

    def emit(
        self,
        speed: int,
        ignition: bool | None = True,
        here: tuple[float, float] | None = None,
        sats: int = 9,
        quarantined: bool = False,
    ) -> "Track":
        self.seq += 1
        lat, lon = here or self.here
        self.positions.append(Position(self.seq, self.at, lat, lon, speed, sats, ignition, quarantined))
        return self

    def dwell(self, seconds: float, ignition: bool | None = True, step_s: int | None = None) -> "Track":
        step = step_s or self.step_s
        for _ in range(int(seconds // step)):
            self.at += timedelta(seconds=step)
            self.emit(0, ignition)
        return self

    def drive(self, east_m: float = 0.0, north_m: float = 0.0, kmh: int = 40) -> "Track":
        n = max(1, ceil(hypot(east_m, north_m) / (kmh / 3.6 * self.step_s)))
        start = self.here
        for i in range(1, n + 1):
            self.at += timedelta(seconds=self.step_s)
            self.here = offset(start, east_m * i / n, north_m * i / n)
            self.emit(kmh)
        return self

    def gap(self, seconds: float) -> "Track":
        self.at += timedelta(seconds=seconds)
        return self

    def jump_to(self, here: tuple[float, float]) -> "Track":
        self.here = here
        return self

    def glitch(self, east_m: float = 0.0, north_m: float = 0.0, speed: int = 40) -> "Track":
        self.at += timedelta(seconds=self.step_s)
        return self.emit(speed, here=offset(self.here, east_m, north_m))
