"""Response shape of a route's usual trip. An allowlist over `trips.route_norms_for`'s row: the route key is the
caller's own path, so it stays out; the rest is an aggregate with no vehicle, plate or money in it."""

from collections.abc import Sequence
from datetime import datetime
from typing import Literal

from rada.api.security.models import ResponseModel
from rada.trips.norms import RouteNorm

DistanceSource = Literal["odometer", "gps"]


class RouteNormOut(ResponseModel):
    """One time-of-day band: from `band_start_hour` to `band_end_hour` (Nairobi, wrapping past midnight; equal for a
    single band that runs all day), the trips it was worked out from, and the 25th, 50th and 75th percentile time
    (seconds) and distance (metres)."""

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

    @classmethod
    def of(cls, n: RouteNorm) -> "RouteNormOut":
        return cls(
            band_start_hour=n.band_start_hour,
            band_end_hour=n.band_end_hour,
            trips=n.trips,
            duration_p25_s=n.duration_p25_s,
            duration_p50_s=n.duration_p50_s,
            duration_p75_s=n.duration_p75_s,
            distance_p25_m=n.distance_p25_m,
            distance_p50_m=n.distance_p50_m,
            distance_p75_m=n.distance_p75_m,
            distance_source=n.distance_source,
            computed_at=n.computed_at,
        )


class RouteNormsOut(ResponseModel):
    """By band start hour. Empty when no band has reached the fleet's minimum trips yet: the screen hides the line."""

    items: list[RouteNormOut]

    @classmethod
    def of(cls, norms: Sequence[RouteNorm]) -> "RouteNormsOut":
        return cls(items=[RouteNormOut.of(n) for n in norms])
