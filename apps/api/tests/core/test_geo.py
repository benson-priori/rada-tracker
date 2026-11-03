import random
from math import asin, atan2, cos, degrees, nan, radians, sin

import pytest

from rada.core import geo
from rada.core.geo import EARTH_RADIUS_M, Disc, distance_m


def test_one_degree_of_latitude_matches_the_sql_earth_radius():
    assert distance_m(0, 0, 1, 0) == pytest.approx(EARTH_RADIUS_M * 3.141592653589793 / 180)


def test_distance_is_symmetric_and_zero_at_the_same_point():
    a, b = (-1.2800, 36.8200), (-1.2858, 36.8253)

    assert distance_m(*a, *b) == pytest.approx(distance_m(*b, *a))
    assert distance_m(*a, *a) == 0


def test_antipodal_points_do_not_raise():
    assert distance_m(0, 0, 0, 180) == pytest.approx(EARTH_RADIUS_M * 3.141592653589793)


def destination(lat: float, lon: float, bearing: float, m: float) -> tuple[float, float]:
    d, b, p = m / EARTH_RADIUS_M, radians(bearing), radians(lat)
    lat2 = asin(sin(p) * cos(d) + cos(p) * sin(d) * cos(b))
    lon2 = radians(lon) + atan2(sin(b) * sin(d) * cos(p), cos(d) - sin(p) * sin(lat2))
    return degrees(lat2), (degrees(lon2) + 180) % 360 - 180


def test_a_disc_holds_exactly_the_points_distance_m_puts_within_its_radius_anywhere_on_the_globe():
    rng = random.Random(20261103)
    for _ in range(20000):
        lat, lon = rng.uniform(-89.99, 89.99), rng.uniform(-180, 180)
        radius = rng.choice((1, 100, 150, 1000, 5000))
        disc = Disc.around(lat, lon, radius)
        point = destination(lat, lon, rng.uniform(0, 360), radius * rng.choice((rng.uniform(0, 3), 1 - 1e-9, 1 + 1e-9)))
        assert disc.holds(*point) == (distance_m(lat, lon, *point) <= radius), (lat, lon, radius, point)


@pytest.mark.parametrize("far", [(0.01, 36.83), (-1.28, 36.83), (-1.28, 36.81)], ids=["north", "east", "west"])
def test_a_disc_refuses_a_point_its_latitude_or_longitude_alone_puts_outside_without_measuring(monkeypatch, far):
    disc = Disc.around(-1.28, 36.82, 100)

    def unmeasured(*_: float) -> float:
        raise AssertionError("measured")

    monkeypatch.setattr(geo, "distance_m", unmeasured)
    assert not disc.holds(*far)


def test_a_disc_reaches_across_the_antimeridian_and_over_a_pole():
    assert Disc.around(0, 179.9995, 150).holds(0, -179.9995)
    assert not Disc.around(0, 179.9995, 100).holds(0, -179.9985)
    assert Disc.around(89.9995, 0, 150).holds(89.9995, 180)


@pytest.mark.parametrize(
    ("lat", "lon", "held"),
    [
        (90, 180, True),
        (-90, -180, True),
        (90.000001, 0, False),
        (-90.000001, 0, False),
        (0, 180.000001, False),
        (0, -180.000001, False),
        (nan, 0, False),
        (0, nan, False),
    ],
)
def test_a_point_is_on_earth_up_to_and_including_the_poles_and_the_antimeridian(lat, lon, held):
    assert geo.on_earth(lat, lon) is held
