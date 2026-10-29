import pytest

from rada.trips.zones import Zone, ZoneSet
from tests.trips.tracks import ALPHA, offset, zones


def test_a_point_inside_two_overlapping_zones_belongs_to_the_nearest_centre():
    near = offset(ALPHA, east_m=40)
    overlapping = ZoneSet(1, (Zone("Wide", ALPHA[0], ALPHA[1], 500, True), Zone("Tight", *near, 50, True)))

    assert overlapping.locate(*offset(ALPHA, east_m=60)).name == "Tight"
    assert overlapping.locate(*offset(ALPHA, east_m=300)).name == "Wide"


def test_zones_sharing_a_centre_give_the_point_to_the_smaller_one_whatever_the_names():
    shared = ZoneSet(1, (Zone("A Town", *ALPHA, 600, True), Zone("Z Stage", *ALPHA, 80, False)))

    assert shared.locate(*offset(ALPHA, east_m=50)).name == "Z Stage"
    assert shared.locate(*offset(ALPHA, east_m=200)).name == "A Town"


def test_the_radius_is_inclusive_and_outside_is_none():
    z = zones()

    assert z.locate(*offset(ALPHA, east_m=99.9)).name == "Alpha Stage"
    assert z.locate(*offset(ALPHA, east_m=101)) is None


def test_the_engine_row_shape_from_the_database_parses():
    row = [{"id": "8f1c", "name": "Kencom", "lat": -1.2858, "lon": 36.8253, "radius_m": 120, "main": True}]

    assert ZoneSet.from_engine_row(3, row) == ZoneSet(3, (Zone("Kencom", -1.2858, 36.8253, 120, True),))


@pytest.mark.parametrize("bad", [("", 0, 0, 10), ("x", 91, 0, 10), ("x", 0, 181, 10), ("x", 0, 0, 0)])
def test_an_invalid_zone_is_refused(bad):
    with pytest.raises(ValueError, match="zone_invalid"):
        Zone(*bad, main=True)


def test_terminus_is_a_main_zone_or_any_zone_when_none_is_main():
    assert zones().is_terminus("Bravo Terminus")
    assert not zones().is_terminus("Mid")
    assert zones(main=False).is_terminus("Mid")
