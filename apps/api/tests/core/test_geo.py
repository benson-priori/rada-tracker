import pytest

from rada.core.geo import EARTH_RADIUS_M, distance_m


def test_one_degree_of_latitude_matches_the_sql_earth_radius():
    assert distance_m(0, 0, 1, 0) == pytest.approx(EARTH_RADIUS_M * 3.141592653589793 / 180)


def test_distance_is_symmetric_and_zero_at_the_same_point():
    a, b = (-1.2800, 36.8200), (-1.2858, 36.8253)

    assert distance_m(*a, *b) == pytest.approx(distance_m(*b, *a))
    assert distance_m(*a, *a) == 0


def test_antipodal_points_do_not_raise():
    assert distance_m(0, 0, 0, 180) == pytest.approx(EARTH_RADIUS_M * 3.141592653589793)
