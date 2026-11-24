"""The label sheet and the scorecard, on synthetic days only: the sheet replays without writing, reads back what it
wrote, and the scorecard holds each engine to the user's marks the way the bar reads."""

import io
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from rada.ops import cli
from rada.trips.evaluation import Window
from rada.trips.evaluation.labels import Row, Scorecard, Unreadable, inert, label_sheet, read_sheet, write_sheet
from tests.trips.scenarios.cbd import CAR_WASH_AT, FUEL_AT, GARAGE_AT, loops, real_run, service_visit, service_zones
from tests.trips.scenarios.test_compare import PLATE, TENANT, FakeSide, engines


async def sheet(track, zones=None) -> list[Row]:
    side = FakeSide(track.positions, zones)
    at = max(p.time for p in track.positions) + timedelta(hours=1)
    return await label_sheet(side, TENANT, Window.ending(at, 1), engines())


def marked(rows: list[Row], engine: int, label: str) -> list[Row]:
    return [replace(r, label=label) if r.engine == engine else r for r in rows]


def round_trip(rows: list[Row]) -> list[Row]:
    out = io.StringIO()
    write_sheet(rows, out)
    return read_sheet(io.StringIO(out.getvalue(), newline=""))


@pytest.mark.asyncio
async def test_four_holding_loops_are_four_trips_under_engine_2_and_one_loop_under_engine_3_unlabelled():
    rows = await sheet(loops(4))

    assert [r.run for r in rows if r.engine == 2] == ["trip"] * 4
    assert [r.run for r in rows if r.engine == 3] == ["loop"]
    assert {r.vehicle for r in rows} == {PLATE} and {r.label for r in rows} == {""}


@pytest.mark.asyncio
async def test_the_sheet_reads_back_as_written():
    rows = await sheet(real_run())

    back = round_trip(rows)

    def seen(r: Row) -> tuple:
        return r.engine, r.run, r.started.replace(microsecond=0), r.ended.replace(microsecond=0)

    assert [seen(r) for r in back] == [seen(r) for r in rows]


@pytest.mark.asyncio
async def test_loops_marked_once_on_engine_2_score_engine_2_below_and_engine_3_at_the_bar():
    card = Scorecard.of(round_trip(marked(await sheet(loops(4)), 2, "loop")))

    two = sum_of(card, 2)
    three = sum_of(card, 3)
    assert (two.counted, two.right, two.named["loop"], two.kinds["loop"]) == (4, 0, 0, 4)
    assert (three.counted, three.named["loop"], three.kinds["loop"]) == (0, 4, 4)
    report = card.report("day.csv")
    assert "trips it counted that were real trips: 0 of 4 (0.0%), bar 98%: below the bar" in report
    assert "stage loops told as loops and never a trip: 4 of 4 (100.0%), bar always: meets the bar" in report


@pytest.mark.asyncio
async def test_a_real_run_marked_as_a_trip_is_found_by_both_engines():
    rows = await sheet(real_run())
    assert Scorecard.of(marked(marked(rows, 2, "trip"), 3, "trip")).marked == 1
    card = Scorecard.of(marked(rows, 3, "trip"))

    for engine in (2, 3):
        score = sum_of(card, engine)
        assert (score.counted, score.right, score.real) == (1, 1, 1)


@pytest.mark.parametrize(
    ("kind", "place", "stay_s", "ignition"),
    [("garage", GARAGE_AT, 4 * 3600, False), ("car_wash", CAR_WASH_AT, 40 * 60, True), ("fuel", FUEL_AT, 5 * 60, True)],
    ids=["garage", "car_wash", "fuel"],
)
@pytest.mark.asyncio
async def test_a_service_visit_marked_once_is_a_wrong_trip_for_engine_2_and_the_right_kind_for_engine_3(
    kind: str, place, stay_s: int, ignition: bool
):
    rows = await sheet(service_visit(place, stay_s, ignition), service_zones())
    assert [r.run for r in rows if r.engine == 2] == ["trip"]
    assert [r.run for r in rows if r.engine == 3] == [kind]

    card = Scorecard.of(round_trip(marked(rows, 2, kind)))

    two, three = sum_of(card, 2), sum_of(card, 3)
    assert (two.counted, two.right, two.named[kind], two.kinds[kind]) == (1, 0, 0, 1)
    assert (three.counted, three.named[kind], three.kinds[kind]) == (0, 1, 1)
    report = card.report("day.csv")
    assert (
        "garage, car wash and fuel visits told as that kind and never a trip: 0 of 1 (0.0%), bar 95%: below the bar"
        in report
    )
    assert (
        "garage, car wash and fuel visits told as that kind and never a trip: 1 of 1 (100.0%), bar 95%: meets the bar"
        in report
    )


def test_a_trip_marked_parked_counts_against_precision_and_unmarked_time_is_not_judged():
    at = datetime(2026, 10, 20, 8, tzinfo=UTC)
    trip = Row(PLATE, 2, "trip", at, at + timedelta(minutes=30))
    unmarked = Row(PLATE, 2, "trip", at + timedelta(hours=2), at + timedelta(hours=3))
    card = Scorecard.of([replace(trip, label="parked"), unmarked])

    score = sum_of(card, 2)
    assert (score.counted, score.right, score.real) == (1, 0, 0)
    assert "real trips it found: 0 of 0 (nothing marked), bar 97%: not measured" in card.report("day.csv")


def sum_of(card: Scorecard, engine: int):
    [score] = card.engines[engine].values()
    return score


def test_a_file_without_the_sheet_columns_is_refused():
    assert round_trip([]) == []
    with pytest.raises(Unreadable) as e:
        read_sheet(io.StringIO("vehicle,label\nKDA,trip\n"))
    assert (e.value.code, e.value.line) == ("labels_unreadable", 1)


def test_an_unknown_label_is_refused_with_its_line():
    text = "vehicle,day,engine,run,started_at,ended_at,from,to,distance_km,label\n" + (
        "KDA,2026-10-20,2,trip,2026-10-20T08:00:00+03:00,2026-10-20T08:40:00+03:00,A,B,9.0,bus\n"
    )
    with pytest.raises(Unreadable) as e:
        read_sheet(io.StringIO(text))
    assert (e.value.code, e.value.line) == ("label_invalid", 2)


def test_a_place_a_spreadsheet_would_run_is_written_inert():
    assert inert("=HYPERLINK(1)") == "'=HYPERLINK(1)" and inert("CBD Stage") == "CBD Stage"


def test_scorecard_from_the_command_line(tmp_path, capsys):
    missing = cli.main(["trips", "scorecard", "--labels", str(tmp_path / "none.csv")])
    assert missing == 1 and "(labels_missing)" in capsys.readouterr().err

    path = tmp_path / "day.csv"
    path.write_text("vehicle,day,engine,run,started_at,ended_at,from,to,distance_km,label\n", encoding="utf-8")
    assert cli.main(["trips", "scorecard", "--labels", str(path)]) == 0
    assert "nothing to score" in capsys.readouterr().out

    path.write_text("vehicle,day,engine,run,started_at,ended_at,from,to,distance_km,label\n", encoding="utf-16")
    assert cli.main(["trips", "scorecard", "--labels", str(path)]) == 0, "PowerShell 5.1's > writes UTF-16"
    assert "nothing to score" in capsys.readouterr().out


def test_label_sheet_refuses_days_out_of_range_before_any_connection(capsys):
    assert cli.main(["trips", "label-sheet", "--tenant", str(TENANT), "--days", "0"]) == 2
    assert "(days_invalid)" in capsys.readouterr().err
