"""The trips CSV and the report pages' cursors, offline: the paging loop runs over a scripted store."""

import csv as stdlib_csv
import io
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import pytest

from rada.core.errors import Forbidden
from rada.reports import csv
from rada.reports.export import COLUMNS, TripsExport, km, minutes, shillings
from rada.reports.models import ExportCursor, ExportPage, ExportRow, VehicleDay, VehicleDaysPage

ACTOR, TENANT = uuid4(), uuid4()
DAY = date(2026, 10, 26)
AT = datetime(2026, 10, 26, 4, 0, tzinfo=UTC)


def trip(n: int, **values) -> ExportRow:
    base = {
        "trip_id": UUID(int=n),
        "day": DAY,
        "plate": "KDA 123A",
        "started_at": AT + timedelta(minutes=10 * n),
        "ended_at": AT + timedelta(minutes=10 * n + 8),
        "start_zone": "Stage",
        "end_zone": "Town",
        "distance_m": 12345,
        "duration_s": 480,
        "expected_cents": 5000,
        "taken_cents": 4950,
        "payments": 3,
    }
    return ExportRow(**{**base, **values})


def vehicle_day(plate: str, day: date) -> VehicleDay:
    return VehicleDay(uuid5(NAMESPACE_URL, plate), plate, day, 0, 0, None, None, None, None, None)


class ScriptedStore:
    def __init__(self, *pages: list[ExportRow] | Exception):
        self.pages = list(pages)
        self.calls: list[tuple] = []

    async def export_rows(self, actor, tenant, to, days=1, after=None, limit=500) -> ExportPage:
        self.calls.append((actor, tenant, to, days, after, limit))
        page = self.pages.pop(0)
        if isinstance(page, Exception):
            raise page
        return ExportPage.of(page, limit)


async def written(store: ScriptedStore, page_rows: int = 2) -> list[str]:
    return [c async for c in TripsExport(store, page_rows).chunks(ACTOR, TENANT, DAY, 7)]  # type: ignore[arg-type]


def parse(chunks: list[str]) -> list[list[str]]:
    return list(stdlib_csv.reader(io.StringIO("".join(chunks).removeprefix(csv.BOM), newline="")))


async def test_each_page_follows_the_last_rows_cursor_until_a_short_page():
    store = ScriptedStore([trip(1), trip(2)], [trip(3)])
    chunks = await written(store)
    assert len(chunks) == 3 and chunks[0].startswith(csv.BOM)
    assert [c[4] for c in store.calls] == [None, ExportCursor(trip(2).started_at, trip(2).trip_id)]
    assert {(c[2], c[3], c[5]) for c in store.calls} == {(DAY, 7, 2)}
    assert [r[-1] for r in parse(chunks)[1:]] == [str(UUID(int=n)) for n in (1, 2, 3)]


async def test_a_full_last_page_costs_one_empty_read_and_no_empty_chunk():
    store = ScriptedStore([trip(1), trip(2)], [])
    chunks = await written(store)
    assert len(store.calls) == 2 and len(chunks) == 2


async def test_an_empty_range_is_a_header_only_file():
    rows = parse(await written(ScriptedStore([])))
    assert rows == [[name for name, _ in COLUMNS]]


async def test_a_refusal_comes_before_the_header():
    chunks = TripsExport(ScriptedStore(Forbidden("feature_off")), 2).chunks(ACTOR, TENANT, DAY)  # type: ignore[arg-type]
    with pytest.raises(Forbidden):
        await anext(chunks)


async def test_a_trip_is_written_in_shillings_km_minutes_and_nairobi_time():
    (_, row) = parse(await written(ScriptedStore([trip(1)])))
    assert dict(zip([n for n, _ in COLUMNS], row, strict=True)) == {
        "Day": "2026-10-26",
        "Plate": "KDA 123A",
        "Started": "2026-10-26 07:10:00",
        "Ended": "2026-10-26 07:18:00",
        "From": "Stage",
        "To": "Town",
        "Distance (km)": "12.345",
        "Duration (min)": "8.0",
        "Expected (KSh)": "50.00",
        "Taken (KSh)": "49.50",
        "Payments": "3",
        "Trip": str(UUID(int=1)),
    }


async def test_hidden_money_and_an_open_trip_are_empty_cells_never_zero():
    open_trip = {"ended_at": None, "end_zone": None, "distance_m": None, "duration_s": None}
    hidden = {"expected_cents": None, "taken_cents": None, "payments": None}
    (_, row) = parse(await written(ScriptedStore([trip(1, **open_trip, **hidden)])))
    assert row[3:4] + row[5:11] == [""] * 7


async def test_a_zone_or_plate_shaped_as_a_formula_is_quoted_out():
    (_, row) = parse(await written(ScriptedStore([trip(1, plate="=KDA", start_zone="@SUM(A1)", end_zone="-1")])))
    assert (row[1], row[4], row[5]) == ("'=KDA", "'@SUM(A1)", "'-1")


def test_unit_conversions_are_exact_and_none_stays_none():
    assert (shillings(0), shillings(1), shillings(250000)) == (Decimal("0.00"), Decimal("0.01"), Decimal("2500.00"))
    assert (km(0), km(999), km(1500)) == (Decimal("0.000"), Decimal("0.999"), Decimal("1.500"))
    assert (minutes(0), minutes(3), minutes(90), minutes(604800)) == (
        Decimal("0.0"),
        Decimal("0.1"),
        Decimal("1.5"),
        Decimal("10080.0"),
    )
    assert shillings(None) is km(None) is minutes(None) is None


def test_a_vehicle_page_counts_vehicles_not_rows():
    days = [DAY - timedelta(days=1), DAY]
    rows = [vehicle_day(p, d) for p in ("KDA 1", "KDB 2") for d in days]
    assert VehicleDaysPage.of(rows, 2).after_plate == "KDB 2"
    assert VehicleDaysPage.of(rows, 3).after_plate is None
    assert VehicleDaysPage.of([], 50) == VehicleDaysPage((), None)


def test_an_export_page_has_a_cursor_only_when_full():
    assert ExportPage.of([trip(1), trip(2)], 2).after == ExportCursor(trip(2).started_at, trip(2).trip_id)
    assert ExportPage.of([trip(1)], 2).after is None
    assert ExportPage.of([], 1).after is None
