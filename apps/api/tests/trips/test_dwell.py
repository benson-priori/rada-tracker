from datetime import UTC, datetime

from rada.trips.dwell import dwell_places, dwell_zones
from tests.trips.tracks import Track

EVENING = datetime(2026, 10, 20, 17, 30, tzinfo=UTC)
PARKED_THEN_STAGE = Track(at=EVENING).dwell(3 * 3600).gap(10 * 3600).drive(east_m=5000).dwell(3600).positions


def test_the_night_parking_spot_is_a_zone_but_never_a_terminus():
    zones = dwell_zones(PARKED_THEN_STAGE)

    park, stage = zones.zones
    assert (park.main, stage.main) == (False, True)
    assert not zones.is_terminus(park.name) and zones.is_terminus(stage.name)


def test_a_place_counts_its_night_hours_in_nairobi_time():
    park, stage = dwell_places(PARKED_THEN_STAGE)

    assert park.mostly_nights and park.night_s == park.still_s
    assert not stage.mostly_nights and stage.night_s == 0
    assert park.still_s > stage.still_s
