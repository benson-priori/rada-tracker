from dataclasses import dataclass
from math import asin, cos, degrees, radians, sin, sqrt

EARTH_RADIUS_M = 6371000
METRES_PER_DEGREE_LAT = 111000.0
"""Less than a degree of latitude spans, so a point this many metres per degree away is surely farther."""
SPAN_SLACK = 1 + 1e-9
"""Widens the longitude span past rounding, so the shortcut never refuses a point `distance_m` puts inside."""


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    a = (
        sin(radians(lat2 - lat1) / 2) ** 2
        + cos(radians(lat1)) * cos(radians(lat2)) * sin(radians(lon2 - lon1) / 2) ** 2
    )
    return EARTH_RADIUS_M * 2 * asin(sqrt(min(1.0, a)))


def nearest_on_line(
    lat: float, lon: float, a_lat: float, a_lon: float, b_lat: float, b_lon: float
) -> tuple[float, float]:
    """Where the straight line from a to b comes nearest the point, as the share of the way from a (0) to b (1), and
    how near it comes in metres. The ground is taken flat around the point, which over the few hundred metres between
    two fixes is out by far less than a fix is."""
    across = radians(1) * EARTH_RADIUS_M
    east = cos(radians(lat)) * across
    ax, ay = (a_lon - lon) * east, (a_lat - lat) * across
    dx, dy = (b_lon - a_lon) * east, (b_lat - a_lat) * across
    run = dx * dx + dy * dy
    share = 0.0 if run == 0 else min(1.0, max(0.0, -(ax * dx + ay * dy) / run))
    return share, sqrt((ax + share * dx) ** 2 + (ay + share * dy) ** 2)


def on_earth(lat: float, lon: float) -> bool:
    """A latitude and longitude some point has; NaN has neither."""
    return -90 <= lat <= 90 and -180 <= lon <= 180


@dataclass(frozen=True, slots=True)
class Disc:
    """The ground within `radius_m` of a point. `holds` and `reach` give what `distance_m` would, but refuse a point
    whose latitude or longitude alone is too far before measuring it, so testing many points against one disc
    measures only the few near it. Both spans are lower bounds of the haversine: a pair `dlat` apart is at least that
    arc of a meridian apart, and one `dlon` apart, with neither latitude poleward of `edge`, at least
    `2R asin(cos(edge) sin(dlon / 2))`."""

    lat: float
    lon: float
    radius_m: float
    lat_span: float
    lon_span: float

    @classmethod
    def around(cls, lat: float, lon: float, radius_m: float) -> "Disc":
        lat_span = radius_m / METRES_PER_DEGREE_LAT
        edge = min(90.0, abs(lat) + lat_span)
        shrink = cos(radians(edge))
        ratio = sin(radius_m / (2 * EARTH_RADIUS_M)) / shrink if shrink > 0 else 1.0
        lon_span = 180.0 if ratio >= 1 else degrees(2 * asin(ratio)) * SPAN_SLACK
        return cls(lat, lon, radius_m, lat_span, lon_span)

    def holds(self, lat: float, lon: float) -> bool:
        return self.reach(lat, lon) is not None

    def reach(self, lat: float, lon: float) -> float | None:
        """How far from the centre a point the disc holds is; None for one it does not."""
        if abs(lat - self.lat) > self.lat_span:
            return None
        dlon = abs(lon - self.lon) % 360
        if min(dlon, 360 - dlon) > self.lon_span:
            return None
        d = distance_m(self.lat, self.lon, lat, lon)
        return d if d <= self.radius_m else None
