import random

import pytest

from rada.core import geo
from rada.core.geo import distance_m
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


@pytest.mark.parametrize(
    "bad", [("", 0, 0, 10), ("x", 91, 0, 10), ("x", 0, 181, 10), ("x", float("nan"), 0, 10), ("x", 0, 0, 0)]
)
def test_an_invalid_zone_is_refused(bad):
    with pytest.raises(ValueError, match="zone_invalid"):
        Zone(*bad, main=True)


def test_terminus_is_a_main_zone_or_any_zone_when_none_is_main():
    assert zones().is_terminus("Bravo Terminus")
    assert not zones().is_terminus("Mid")
    assert zones(main=False).is_terminus("Mid")


def test_termini_laid_over_a_set_replace_same_named_zones_and_add_the_rest_keeping_the_version():
    base = zones(version=7, main=False)
    mid = base.zones[1]
    gamma = offset(ALPHA, east_m=20000)
    seen = base.with_termini([Zone("Mid", mid.lat, mid.lon, 150, False, "stage"), Zone("Gamma", *gamma, 150, False)])

    assert seen.version == 7
    assert [(z.name, z.main, z.kind, z.radius_m) for z in seen.zones] == [
        ("Alpha Stage", False, "stage", 100),
        ("Bravo Terminus", False, "stage", 100),
        ("Mid", True, "stage", 150),
        ("Gamma", True, "stage", 150),
    ]
    assert seen.is_terminus("Mid") and seen.is_terminus("Gamma") and not seen.is_terminus("Alpha Stage")
    assert base.with_termini(()) is base


def test_termini_laid_over_a_set_that_were_none_of_its_own_are_unlearned_and_its_routes_cannot_judge_them():
    base = zones()
    mid = base.zones[1]
    gamma = offset(ALPHA, east_m=20000)
    seen = base.with_termini([Zone("Bravo Terminus", *ALPHA, 300, True), Zone("Mid", mid.lat, mid.lon, 150, False)])
    again = seen.with_termini([Zone("Gamma", *gamma, 150, False)])

    assert base.unlearned == frozenset() and base.routes_judge("Mid")
    assert seen.unlearned == {"Mid"}, "Bravo was a terminus already"
    assert again.unlearned == {"Mid", "Gamma"}
    assert not again.routes_judge("Mid") and not again.routes_judge("Gamma") and again.routes_judge("Bravo Terminus")
    assert zones(main=False).with_termini([Zone("Mid", mid.lat, mid.lon, 150, False)]).unlearned == frozenset()


def test_a_learned_route_names_its_ends_by_zone_id_and_the_engine_reads_them_as_zone_names():
    rows = [
        {"id": "z1", "name": "Kencom", "lat": -1.2858, "lon": 36.8253, "radius_m": 120, "main": True},
        {"id": "z2", "name": "Ngong", "lat": -1.3612, "lon": 36.6551, "radius_m": 150, "main": True},
    ]
    route = {
        "id": "r1",
        "origin": "z1",
        "destination": "z2",
        "confidence": 0.75,
        "checkpoints": [{"lat": -1.30, "lon": 36.78}, {"lat": -1.33, "lon": 36.72}],
    }

    z = ZoneSet.from_engine_row(4, rows, [route])

    (learned,) = z.routes
    assert (learned.origin, learned.destination, learned.confidence) == ("Kencom", "Ngong", 0.75)
    assert [(c.lat, c.lon) for c in learned.checkpoints] == [(-1.30, 36.78), (-1.33, 36.72)]
    assert z.routes_from("Kencom") == (learned,) and z.routes_from("Ngong") == ()


def test_a_route_whose_end_is_not_a_zone_of_the_set_is_refused():
    rows = [{"id": "z1", "name": "Kencom", "lat": -1.2858, "lon": 36.8253, "radius_m": 120, "main": True}]
    route = {"id": "r1", "origin": "z1", "destination": "gone", "confidence": 0.5, "checkpoints": []}

    with pytest.raises(KeyError):
        ZoneSet.from_engine_row(4, rows, [route])


def test_a_point_belongs_to_what_measuring_every_zone_would_give_it():
    rng = random.Random(20261103)
    for _ in range(200):
        zs = ZoneSet(
            1,
            tuple(
                Zone(f"z{i}", rng.uniform(-1.30, -1.27), rng.uniform(36.80, 36.84), rng.choice((50, 120, 600)), True)
                for i in range(12)
            ),
        )
        lat, lon = rng.uniform(-1.31, -1.26), rng.uniform(36.79, 36.85)
        held = [(d, z.radius_m, z.name, z) for z in zs.zones if (d := distance_m(z.lat, z.lon, lat, lon)) <= z.radius_m]
        assert zs.locate(lat, lon) == (min(held)[3] if held else None)


def test_a_position_measures_only_the_zones_near_it(monkeypatch):
    row = ZoneSet(1, tuple(Zone(f"Stage {i}", ALPHA[0], ALPHA[1] + i * 0.01, 100, True) for i in range(50)))
    measured = []

    def counted(*args: float) -> float:
        measured.append(args)
        return distance_m(*args)

    monkeypatch.setattr(geo, "distance_m", counted)
    assert row.locate(*offset(ALPHA, east_m=30)).name == "Stage 0"
    assert len(measured) == 1
