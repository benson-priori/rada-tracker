from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

from rada.core.geo import distance_m
from rada.core.opday import NAIROBI
from rada.trips.positions import Position
from rada.trips.zones import Zone, ZoneSet

CELL_MICRODEG = 2000
MAX_GAP_S = 300
MIN_SPACING_M = 1500
NIGHT_FROM, NIGHT_UNTIL = 20, 5
"""Night is 20:00 to 05:00 Nairobi time, when a vehicle that stands still is parked rather than at a stage."""


def at_night(at: datetime) -> bool:
    local = at.astimezone(NAIROBI)
    return local.hour >= NIGHT_FROM or local.hour < NIGHT_UNTIL


SELDOM_SHARE = 0.34
"""A place visited on no more than a third of a vehicle's days is one it goes to now and then, not one it works."""


@dataclass(frozen=True, slots=True)
class Place:
    lat: float
    lon: float
    still_s: float
    night_s: float
    days: int
    operating_days: int = 0
    """Every day the vehicle stood still anywhere, so `days` can be read as often or seldom rather than as a count.
    A terminus is visited on nearly all of them; a garage on a few."""

    @property
    def mostly_nights(self) -> bool:
        return self.night_s * 2 > self.still_s

    @property
    def day_s(self) -> float:
        return max(self.still_s - self.night_s, 0.0)

    @property
    def day_s_per_visit(self) -> float:
        return self.day_s / self.days if self.days else 0.0

    @property
    def seldom(self) -> bool:
        """Visited on few of the vehicle's days: a service visit comes round now and then, a stage every day."""
        return self.operating_days > 0 and self.days <= SELDOM_SHARE * self.operating_days


@dataclass(frozen=True, slots=True)
class Still:
    time: datetime
    lat: float
    lon: float
    s: float


class StillLog:
    """A vehicle's still fixes, each with the time until the next fix capped at 5 minutes so an upload pause is no
    stop. Fed its time-ordered history page by page; `cut` ends a span, so the next span's first fix is no gap."""

    def __init__(self) -> None:
        self.stills: list[Still] = []
        self._last: Position | None = None

    def feed(self, ps: Iterable[Position]) -> None:
        for b in ps:
            a = self._last
            if a is not None and a.speed == 0 and a.sats >= 4 and a.has_fix:
                self.stills.append(Still(a.time, a.lat, a.lon, min((b.time - a.time).total_seconds(), MAX_GAP_S)))
            self._last = b

    def cut(self) -> None:
        self._last = None

    def places(self, k: int = 6, radius_m: int = 150) -> list[Place]:
        """The places the vehicle stands still longest, longest first; places closer than 1.5 km to a longer one are
        skipped. Each place's time counts every still fix within `radius_m` of its centre."""
        dwell: Counter[tuple[int, int]] = Counter()
        pts: dict[tuple[int, int], list[tuple[float, float]]] = defaultdict(list)
        for a in self.stills:
            cell = (round(a.lat * 1e6) // CELL_MICRODEG, round(a.lon * 1e6) // CELL_MICRODEG)
            dwell[cell] += a.s
            pts[cell].append((a.lat, a.lon))
        chosen: list[tuple[float, float]] = []
        for cell, _ in dwell.most_common():
            lat = sum(x for x, _ in pts[cell]) / len(pts[cell])
            lon = sum(y for _, y in pts[cell]) / len(pts[cell])
            if all(distance_m(lat, lon, a, b) > MIN_SPACING_M for a, b in chosen):
                chosen.append((lat, lon))
            if len(chosen) == k:
                break
        still, night, days = [0.0] * len(chosen), [0.0] * len(chosen), [set() for _ in chosen]
        for a in self.stills:
            for i, (lat, lon) in enumerate(chosen):
                if distance_m(a.lat, a.lon, lat, lon) <= radius_m:
                    local = a.time.astimezone(NAIROBI)
                    still[i] += a.s
                    night[i] += a.s if at_night(a.time) else 0
                    days[i].add(local.date())
                    break
        operating = len({a.time.astimezone(NAIROBI).date() for a in self.stills})
        places = [Place(lat, lon, still[i], night[i], len(days[i]), operating) for i, (lat, lon) in enumerate(chosen)]
        return sorted(places, key=lambda p: -p.still_s)


def dwell_places(ps: Sequence[Position], k: int = 6, radius_m: int = 150) -> list[Place]:
    log = StillLog()
    log.feed(ps)
    return log.places(k, radius_m)


def dwell_zones(ps: Sequence[Position], k: int = 6, radius_m: int = 150) -> ZoneSet:
    """Zones at the places a vehicle stands still longest. Every daytime place is a terminus; a place where it mostly
    stands at night is where it parks, so it is a zone but never a terminus."""
    places = dwell_places(ps, k, radius_m)
    return ZoneSet(
        1, tuple(Zone(f"Z{i + 1}", p.lat, p.lon, radius_m, not p.mostly_nights) for i, p in enumerate(places))
    )
