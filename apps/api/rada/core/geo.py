from math import asin, cos, radians, sin, sqrt

EARTH_RADIUS_M = 6371000


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    a = (
        sin(radians(lat2 - lat1) / 2) ** 2
        + cos(radians(lat1)) * cos(radians(lat2)) * sin(radians(lon2 - lon1) / 2) ** 2
    )
    return EARTH_RADIUS_M * 2 * asin(sqrt(min(1.0, a)))
