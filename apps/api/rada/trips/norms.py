"""Route norms: how long a route's trips usually take and how far they run, per time band of the Nairobi day, worked
out from the tenant's completed trips over the learning window (`trips.route_norm_trips`). They are for display only:
nothing here changes a trip, its judgement, its pay or any count.

A trip's band is the one its departure falls in, by Nairobi local hour; a band runs from its start hour to the next
start, and the last wraps past midnight to the first. A trip's distance is its odometer run when both readings are
there and the run is plausible (positive, and no faster on average than the thresholds' `jump_kmh` allows), else the
engine's GPS distance. A band with fewer trips than the thresholds' `norm_min_trips` is not published."""

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any, Literal, Protocol
from uuid import UUID

from rada.core.opday import NAIROBI

ODOMETER: Literal["odometer"] = "odometer"
GPS: Literal["gps"] = "gps"
DONE, ARRIVED = "done", "arrived"
QUARTILES = (0.25, 0.5, 0.75)

type DistanceSource = Literal["odometer", "gps"]


@dataclass(frozen=True, slots=True)
class NormConfig:
    """The norm settings of the thresholds in force: the Nairobi hours where a band starts, the fewest trips a band
    needs to be published, and the fastest average speed an odometer run may imply."""

    band_hours: tuple[int, ...]
    min_trips: int
    max_kmh: float

    def __post_init__(self) -> None:
        if not self.band_hours or any(not 0 <= h <= 23 for h in self.band_hours):
            raise ValueError("norm_band_hours is one or more hours of 0..23")
        if self.min_trips < 1 or self.max_kmh <= 0:
            raise ValueError("norm_min_trips and jump_kmh are positive")
        object.__setattr__(self, "band_hours", tuple(sorted(set(self.band_hours))))

    @classmethod
    def from_thresholds(cls, row: Mapping[str, Any]) -> "NormConfig":
        """The active `trips.engine_thresholds` row; a missing column fails loudly instead of running on a default."""
        hours = tuple(int(h) for h in row["norm_band_hours"])
        return cls(hours, int(row["norm_min_trips"]), float(row["jump_kmh"]))

    def band(self, at: datetime) -> int:
        """The start hour of the band `at` falls in; an hour before the first start belongs to the last band."""
        hour = at.astimezone(NAIROBI).hour
        return max((h for h in self.band_hours if h <= hour), default=self.band_hours[-1])


@dataclass(frozen=True, slots=True)
class NormTrip:
    """A closed trip with a route key as the norms read it (`trips.route_norm_trips`)."""

    id: UUID
    route_key: str
    started_at: datetime
    ended_at: datetime
    status: str
    close_reason: str | None
    stale_close: bool
    distance_m: int | None
    departure_odometer_m: int | None
    arrival_odometer_m: int | None

    @property
    def seconds(self) -> float:
        return (self.ended_at - self.started_at).total_seconds()

    @property
    def counts(self) -> bool:
        """A completed revenue trip: it arrived and passed its checks. A Partial trip, a stale close and a run the
        engine closed any other way, a version 2 holding loop's `returned_to_origin` among them, never shape a norm."""
        return self.status == DONE and self.close_reason == ARRIVED and not self.stale_close and self.seconds > 0

    def distance(self, max_kmh: float) -> tuple[int, DistanceSource] | None:
        """The trip's distance and where it came from: the odometer when its run is plausible, else GPS; none when
        neither is usable."""
        run = self._odometer_run(max_kmh)
        if run is not None:
            return run, ODOMETER
        if self.distance_m is not None and self.distance_m > 0:
            return self.distance_m, GPS
        return None

    def _odometer_run(self, max_kmh: float) -> int | None:
        if self.departure_odometer_m is None or self.arrival_odometer_m is None:
            return None
        run = self.arrival_odometer_m - self.departure_odometer_m
        if run <= 0 or self.seconds <= 0 or run / self.seconds * 3.6 > max_kmh:
            return None
        return run


@dataclass(frozen=True, slots=True)
class Norm:
    """One route's usual trip in one band, as `trips.route_norms_apply` takes it."""

    route_key: str
    band: int
    trips: int
    duration_p25_s: int
    duration_p50_s: int
    duration_p75_s: int
    distance_p25_m: int
    distance_p50_m: int
    distance_p75_m: int
    distance_source: DistanceSource

    @classmethod
    def of(cls, route_key: str, band: int, found: Sequence[tuple[float, int, DistanceSource]]) -> "Norm":
        """The band's quartiles of `found` (seconds, metres, source). Its source is the odometer only when every
        distance came from one, so a label never claims more than the weakest reading behind it."""
        durations = sorted(s for s, _, _ in found)
        distances = sorted(m for _, m, _ in found)
        source = ODOMETER if all(src == ODOMETER for _, _, src in found) else GPS
        return cls(
            route_key,
            band,
            len(found),
            *(_whole(percentile(durations, q)) for q in QUARTILES),
            *(_whole(percentile(distances, q)) for q in QUARTILES),
            source,
        )

    def row(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class RouteNorm:
    """A published norm as an owner reads it (`trips.route_norms_for`): only bands at or above `norm_min_trips`,
    each with the hour it ends at under the band hours in force."""

    route_key: str
    band_start_hour: int
    band_end_hour: int
    trips: int
    duration_p25_s: int
    duration_p50_s: int
    duration_p75_s: int
    distance_p25_m: int
    distance_p50_m: int
    distance_p75_m: int
    distance_source: DistanceSource
    computed_at: datetime


@dataclass(frozen=True, slots=True)
class Norms:
    """The norms to publish, the trips that fed any band, and the bands left out as too thin."""

    rows: tuple[Norm, ...]
    counted: int
    thin: int

    def payload(self) -> list[dict[str, object]]:
        return [n.row() for n in self.rows]


class NormsSide(Protocol):
    async def norm_config(self) -> NormConfig: ...

    async def norm_trips(
        self,
        tenant: UUID,
        from_: datetime,
        to: datetime,
        after_started: datetime | None,
        after_id: UUID | None,
        limit: int,
    ) -> Sequence[NormTrip]: ...

    async def norms_apply(self, tenant: UUID, rows: Sequence[Mapping[str, object]]) -> int: ...


def learn(trips: Iterable[NormTrip], config: NormConfig) -> Norms:
    """The norms of `trips` per (route key, band), by route key then band start; a trip that does not count, or has no
    usable distance, feeds none, and a band under `min_trips` is counted as thin and left out."""
    bands: dict[tuple[str, int], list[tuple[float, int, DistanceSource]]] = defaultdict(list)
    for trip in trips:
        distance = trip.distance(config.max_kmh) if trip.counts else None
        if distance is None:
            continue
        bands[trip.route_key, config.band(trip.started_at)].append((trip.seconds, *distance))
    rows = [Norm.of(key, band, found) for (key, band), found in sorted(bands.items()) if len(found) >= config.min_trips]
    return Norms(tuple(rows), sum(map(len, bands.values())), len(bands) - len(rows))


def percentile(ordered: Sequence[float], q: float) -> float:
    """The `q` quantile of the ascending `ordered`, interpolated linearly between the closest ranks."""
    if not ordered or not 0 <= q <= 1:
        raise ValueError("a quantile in 0..1 of one or more values")
    at = q * (len(ordered) - 1)
    low = math.floor(at)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (at - low)


def _whole(value: float) -> int:
    return math.floor(value + 0.5)
