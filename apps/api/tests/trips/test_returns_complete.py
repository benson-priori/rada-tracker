import pytest

from rada.trips.events import CloseReason
from rada.trips.machine import MachineConfig
from rada.trips.outings import NoiseConfig
from rada.trips.zones import ZoneSet
from tests.trips.scenarios.cbd import through, v2, v3
from tests.trips.tracks import ALPHA, Track, zones

RETURN_COMPLETE_M = 15000


def out_and_back(north_m: float) -> list:
    return Track(here=ALPHA).dwell(60).drive(north_m=north_m).drive(north_m=-north_m).dwell(60).positions


def returned(engine, north_m: float, zone_set: ZoneSet | None = None) -> dict:
    [trip] = through(engine, out_and_back(north_m), zone_set or zones()).trips
    assert trip["reason"] == CloseReason.RETURNED_TO_ORIGIN.value
    return trip


@pytest.mark.parametrize("engine", [v2, v3])
def test_a_return_that_travelled_the_distance_is_done_and_keeps_its_reason(engine):
    trip = returned(engine(return_complete_m=RETURN_COMPLETE_M), 8000)

    assert trip["distance_m"] >= RETURN_COMPLETE_M
    assert (trip["status"], trip["reasons"], trip["end_zone"]) == ("done", [], "Alpha Stage")


@pytest.mark.parametrize("engine", [v2, v3])
def test_a_shorter_return_stays_short(engine):
    trip = returned(engine(return_complete_m=RETURN_COMPLETE_M), 6000)

    assert trip["distance_m"] < RETURN_COMPLETE_M
    assert (trip["status"], trip["reasons"]) == ("short", [CloseReason.RETURNED_TO_ORIGIN.value])


@pytest.mark.parametrize("engine", [v2, v3])
def test_without_the_setting_every_return_is_short(engine):
    trip = returned(engine(), 8000)

    assert (trip["status"], trip["reasons"]) == ("short", [CloseReason.RETURNED_TO_ORIGIN.value])


def test_it_is_off_and_seeded_unless_a_config_asks():
    assert MachineConfig().return_complete_m == 0.0
    assert "return_complete_m" in MachineConfig.seeded and "return_complete_m" in NoiseConfig.seeded
