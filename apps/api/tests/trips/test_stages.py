from typing import Any
from uuid import uuid4

import pytest

from rada.trips.stages import BUNDLED, BUNDLED_KEY, Catalogue, CatalogueInvalid, PgCatalogues
from tests.contract import RecordingDb, grants
from tests.trips.tracks import BASE, offset


def stage(sid: str, east_m: float, radius_m: int = 50, name: str | None = None) -> dict[str, Any]:
    lat, lon = offset(BASE, east_m=east_m)
    return {"id": sid, "name": name or f"Stage {sid}", "lat": lat, "lon": lon, "radius_m": radius_m}


def doc(**over: Any) -> dict[str, Any]:
    d = {
        "schema_version": 1,
        "license": "CC0-1.0",
        "attribution": "Digital Matatus",
        "source": "Test feed",
        "stages": [stage("A", 0), stage("B", 1000), stage("C", 2000)],
        "routes": [{"id": "r1", "name": "A to C", "stages": ["A", "B", "C"]}],
    }
    return d | over


def test_the_bundled_catalogue_loads_whole_with_its_licence():
    cat = Catalogue.read(BUNDLED, BUNDLED_KEY)

    assert (len(cat.stages), len(cat.routes)) == (4273, 272)
    assert cat.meta["licence"] == "CC0-1.0" and cat.meta["attribution"]
    assert all(sid in cat.stages for r in cat.routes for sid in r.stages)


def test_the_payload_is_what_the_database_lists_back():
    cat = Catalogue.parse(doc(), "test")
    meta, stages, routes = cat.payload()
    stops = [{"stop_id": s["id"], **s} for s in stages]
    rows = [{"route_id": r["id"], "stops": r["stages"], **r} for r in routes]

    back = Catalogue.from_rows("test", stops, rows)

    assert (back.stages, back.routes) == (cat.stages, cat.routes)
    assert (meta["title"], meta["licence"], meta["active"]) == ("Test feed", "CC0-1.0", True)


@pytest.mark.parametrize(
    ("over", "hint"),
    [
        ({"schema_version": 2}, "catalogue_invalid"),
        ({"license": ""}, "catalogue_invalid"),
        ({"attribution": None}, "catalogue_invalid"),
        ({"stages": []}, "catalogue_invalid"),
        ({"source": "x" * 121}, "catalogue_invalid"),
        ({"license": "x" * 41}, "catalogue_invalid"),
        ({"attribution": "x" * 501}, "catalogue_invalid"),
        ({"source_url": "https://" + "x" * 300}, "catalogue_invalid"),
        ({"source": "Test\x07feed"}, "catalogue_invalid"),
        ({"stages": [stage("A", 0), stage("A", 10)]}, "stages_invalid"),
        ({"stages": [stage("A", 0, radius_m=10)]}, "stages_invalid"),
        ({"stages": [stage("A", 0, radius_m=151)]}, "stages_invalid"),
        ({"stages": [{**stage("A", 0), "lat": 0, "lon": 0}]}, "stages_invalid"),
        ({"stages": [{**stage("A", 0), "lat": "1.2"}]}, "stages_invalid"),
        ({"stages": [{**stage("A", 0), "lat": True}]}, "stages_invalid"),
        ({"stages": [stage("A", 0, name="Ken\x00com")]}, "stages_invalid"),
        ({"stages": [stage("A" * 41, 0)]}, "stages_invalid"),
        ({"stages": [stage("A B", 0)]}, "stages_invalid"),
        ({"stages": [stage("Kencomé", 0)]}, "stages_invalid"),
        ({"routes": [{"id": "r1", "name": "x", "stages": ["A", "B"], "short_name": "x" * 41}]}, "routes_invalid"),
        ({"routes": [{"id": "r1", "name": "A to Z", "stages": ["A", "Z"]}]}, "routes_invalid"),
        ({"routes": [{"id": "r1", "name": "A only", "stages": ["A"]}]}, "routes_invalid"),
        ({"routes": [{"id": "r1", "name": "x", "stages": ["A", "B"] * 151}]}, "routes_invalid"),
        ({"routes": [{"id": "r1", "name": "x", "stages": ["A", "B"]}] * 2}, "routes_invalid"),
        ({"routes": [{"id": "", "name": "x", "stages": ["A", "B"]}]}, "routes_invalid"),
    ],
)
def test_a_document_that_breaks_a_rule_is_refused_with_its_hint(over, hint):
    with pytest.raises(CatalogueInvalid) as e:
        Catalogue.parse(doc(**over), "test")

    assert e.value.hint == hint


@pytest.mark.parametrize(
    ("given", "sent"),
    [("2019", None), ("2019-05-30", "2019-05-30"), ("2019-02-30", None), ("30/05/2019", None), (None, None)],
)
def test_a_data_date_goes_to_the_database_only_as_a_whole_date(given, sent):
    assert Catalogue.parse(doc(data_date=given), "test").meta["data_date"] == sent


@pytest.mark.parametrize(("given", "sent"), [(0, 0), (1, 1), (2, None), (True, None), (1.0, None), ("1", None)])
def test_a_direction_other_than_0_or_1_is_dropped(given, sent):
    routes = [{"id": "r1", "name": "A to C", "stages": ["A", "B", "C"], "direction_id": given}]

    (route,) = Catalogue.parse(doc(routes=routes), "test").routes

    assert route.direction_id == sent


@pytest.mark.parametrize(
    ("over", "dropped"),
    [
        ({}, ()),
        ({"data_date": "2019-05-30"}, ()),
        ({"data_date": ""}, ()),
        ({"data_date": 2019}, ("data_date 2019 is not a whole YYYY-MM-DD date, so it is stored blank",)),
        ({"data_date": "x" * 60}, (f"data_date '{'x' * 39} is not a whole YYYY-MM-DD date, so it is stored blank",)),
        (
            {
                "routes": [
                    {"id": f"r{d}", "name": "A to C", "stages": ["A", "B", "C"], "direction_id": d} for d in (0, 2, 3)
                ]
            },
            ("2 routes' direction_id is not 0 or 1, so it is stored blank",),
        ),
    ],
)
def test_every_value_parse_stores_blank_is_named(over, dropped):
    assert Catalogue.parse(doc(**over), "test").dropped == dropped


def test_ids_keep_the_slash_and_apostrophe_the_feed_uses():
    cat = Catalogue.parse(
        doc(
            stages=[stage("0001RCK/", 0), stage("O'B", 900), stage("0711`WI", 1800), stage("0710IM&", 2700)], routes=[]
        ),
        "test",
    )

    assert set(cat.stages) == {"0001RCK/", "O'B", "0711`WI", "0710IM&"}


def test_near_lists_every_stage_in_reach_nearest_first_across_cells():
    cat = Catalogue.parse(doc(stages=[stage("B", 0), stage("A", 0), stage("C", 260), stage("D", 600)]), "test")
    lat, lon = offset(BASE, east_m=100)

    found = cat.near(lat, lon, 300)

    assert [s.id for _, s in found] == ["A", "B", "C"]
    assert cat.nearest(lat, lon, 50) is None and cat.nearest(*offset(BASE, east_m=590), 100).id == "D"


def test_a_route_s_first_and_last_stages_are_its_ends():
    cat = Catalogue.parse(doc(), "test")

    assert [cat.is_end(s) for s in "ABC"] == [True, False, True]
    assert [r.id for r in cat.routes_through(["B"])] == ["r1"] and cat.routes_through(["Z"]) == []


def test_rows_drop_unknown_stops_and_routes_left_with_one_stage():
    stops = [{"stop_id": "A", "name": "A", "lat": -1.28, "lon": 36.82, "radius_m": 50}]
    rows = [
        {"route_id": "r1", "name": "A to B", "stops": ["A", "B"]},
        {"route_id": "r2", "name": "A loop", "stops": ["A", "X", "A"]},
    ]

    cat = Catalogue.from_rows("test", stops, rows)

    assert [(r.id, r.stages) for r in cat.routes] == [("r2", ("A", "A"))]


async def test_the_catalogue_load_is_the_apis_alone_and_on_the_contract():
    db = RecordingDb("rada_api")

    await PgCatalogues(db, uuid4()).load(Catalogue.parse(doc(), "test"))

    assert [fn for fn, _ in db.calls] == ["fleet.stage_catalogue_load"]
    assert {r for (fn, _), roles in grants().items() if fn == "fleet.stage_catalogue_load" for r in roles} == {
        "rada_api"
    }
