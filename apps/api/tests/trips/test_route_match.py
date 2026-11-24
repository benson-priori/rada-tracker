from datetime import UTC, datetime

from rada.trips.route_match import Fit, Passages, fits, in_order, leading
from rada.trips.stages import Catalogue, Route
from tests.trips.test_stages import doc, stage
from tests.trips.tracks import BASE, Track

IDS = [f"S{i}" for i in range(6)]
OUT = Route("out", "S0 to S5", tuple(IDS))
BACK = Route("back", "S5 to S0", tuple(reversed(IDS)))
CAT = Catalogue.parse(
    doc(
        stages=[stage(sid, 1000 * i) for i, sid in enumerate(IDS)],
        routes=[
            {"id": "out", "name": "S0 to S5", "stages": IDS},
            {"id": "back", "name": "S5 to S0", "stages": IDS[::-1]},
            {"id": "short", "name": "S0 to S2", "stages": IDS[:3]},
        ],
    ),
    "test",
)


def steps(*ids: str) -> list[frozenset[str]]:
    return [frozenset({sid}) for sid in ids]


def test_passages_are_the_stages_driven_through_in_order_once_each():
    t = Track(here=BASE, step_s=1).dwell(60).drive(east_m=5000).dwell(60).drive(east_m=-2500)
    p = Passages(CAT)

    p.feed(t.positions[:300])
    p.feed(t.positions[300:])

    assert p.steps == steps("S0", "S1", "S2", "S3", "S4", "S5", "S4", "S3")


def test_a_quarantined_or_fixless_position_passes_no_stage():
    t = Track(here=BASE).emit(0, quarantined=True).emit(0, here=(0.0, 0.0))
    p = Passages(CAT)

    p.feed(t.positions)

    assert p.steps == []


def test_in_order_counts_the_longest_run_along_the_route():
    trip = steps("S0", "S1", "S3", "S2", "S4", "S5")

    assert (in_order(trip, OUT), in_order(trip, BACK)) == (5, 2)


def test_a_loop_terminus_counts_its_first_passage_only():
    loop = Route("loop", "S0 round", ("S0", "S1", "S2", "S3", "S0"))

    assert in_order(steps("S0", "S1", "S2", "S3", "S0"), loop) == 4


def test_a_route_fits_with_four_stages_in_order_on_one_day_and_scores_its_best_day():
    out_then_back = [steps(*IDS), steps(*IDS[::-1])]
    there_and_back = [steps(*IDS, *IDS[::-1])]

    assert [(f.route.id, f.in_order) for f in fits(out_then_back, CAT)] == [("back", 6), ("out", 6)]
    assert [(f.route.id, f.in_order) for f in fits(there_and_back, CAT)] == [("out", 6)]
    assert fits([steps("S0", "S1", "S2"), steps("S3", "S4", "S5")], CAT) == []


def test_each_nairobi_day_is_its_own_run_from_where_the_vehicle_stood_overnight():
    evening = datetime(2026, 10, 20, 15, 0, tzinfo=UTC)
    t = Track(at=evening, here=BASE, step_s=1).drive(east_m=5000).gap(12 * 3600).drive(east_m=-5000)
    p = Passages(CAT)

    p.feed(t.positions)

    assert p.days == [steps(*IDS), steps(*IDS[::-1])]


def test_leading_keeps_every_fit_within_one_stage_of_the_best():
    a, b, c = (Fit(Route(r, r, ("x", "y")), n, n) for r, n in (("a", 8), ("b", 7), ("c", 6)))

    assert leading([a, b, c]) == [a, b] and leading([]) == []
