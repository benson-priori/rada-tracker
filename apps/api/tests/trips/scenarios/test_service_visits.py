"""The user, 2026-11-04: "sometimes we are just going to garage, sometimes for carwash, etc." and "garage, car wash and
fuel visits are also noises".

Each place sits well past `loop_max_m`, so distance alone cannot tell these runs from real ones: only the kind of the
place the vehicle stopped at can. Under version 2 each visit is a trip back to its origin. Under version 3 each is one
noise run of that place's kind and no trip."""

import pytest

from tests.trips.scenarios.cbd import (
    CAR_WASH_AT,
    FUEL_AT,
    GARAGE_AT,
    service_visit,
    service_zones,
    through,
    v2,
    v3,
)

VISITS = (
    ("garage", GARAGE_AT, 4 * 3600, False, "timeout"),
    ("car_wash", CAR_WASH_AT, 40 * 60, True, "returned_to_origin"),
    ("fuel", FUEL_AT, 5 * 60, True, "returned_to_origin"),
)
"""Each visit with the reason version 2 closes it under: a garage stay of hours outruns `timeout_fallback_s`, so today
it is a timed-out trip, and the shorter visits are trips back to their origin. All three are trips, which is the
baseline, and under version 3 none of them is."""
IDS = [kind for kind, *_ in VISITS]
FIELDS = ("kind", "place", "stay_s", "ignition", "v2_reason")


@pytest.mark.parametrize(FIELDS, VISITS, ids=IDS)
def test_v2_counts_a_service_visit_as_a_trip(kind: str, place, stay_s: int, ignition: bool, v2_reason: str):
    out = through(v2(), service_visit(place, stay_s, ignition).positions, service_zones())

    assert out.trips, f"version 2 makes a {kind} visit a trip, which is the baseline"
    assert out.reasons == [v2_reason]
    assert out.runs == []


@pytest.mark.parametrize(FIELDS, VISITS, ids=IDS)
def test_v3_makes_a_service_visit_one_noise_run_of_that_kind_and_no_trip(
    kind: str, place, stay_s: int, ignition: bool, v2_reason: str
):
    out = through(v3(), service_visit(place, stay_s, ignition).positions, service_zones())

    assert out.trips == []
    assert out.runs == [(kind, 1)]
    [run] = out.noise
    assert run["zone"] == "CBD Stage"
    assert run["returned_at"] is not None


def test_v3_tells_a_garage_visit_from_a_car_wash_visit_by_the_place_not_the_stay():
    """The same stay at two places is two kinds, so a kind is never guessed from how long the vehicle stood."""
    stay = 40 * 60
    garage = through(v3(), service_visit(GARAGE_AT, stay).positions, service_zones())
    wash = through(v3(), service_visit(CAR_WASH_AT, stay).positions, service_zones())

    assert (garage.runs, wash.runs) == ([("garage", 1)], [("car_wash", 1)])
