"""Reports wrappers against the published SQL surface, offline: every call is checked by `tests.contract`."""

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from rada.reports.export import TripsExport
from rada.reports.models import ExportCursor, ExportRow, FleetDay, VehicleDay
from rada.reports.store import ReportsStore
from tests.contract import RecordingDb, assert_matches_type, grants, signatures

pytestmark = pytest.mark.skipif("reports.fleet_days" not in signatures(), reason="migration 0035 not landed")

ACTOR, TENANT, TRIP = uuid4(), uuid4(), uuid4()
DAY = date(2026, 10, 26)


def published(role: str) -> set[str]:
    return {fn for (fn, _), roles in grants().items() if fn.startswith("reports.") and role in roles}


async def test_every_api_call_is_on_the_contract_and_every_api_procedure_is_wrapped():
    db = RecordingDb("rada_api")
    s = ReportsStore(db)
    await s.first_days(ACTOR, TENANT)
    await s.fleet_days(ACTOR, TENANT)
    await s.fleet_days(ACTOR, TENANT, DAY, 7)
    await s.vehicle_days(ACTOR, TENANT)
    await s.vehicle_days(ACTOR, TENANT, DAY, 7, "KDA 123A", 200)
    await s.day_summary(ACTOR, TENANT, DAY)
    await s.export_rows(ACTOR, TENANT, DAY)
    await s.export_rows(ACTOR, TENANT, DAY, 31, ExportCursor(datetime(2026, 10, 1, 4, tzinfo=UTC), TRIP), 1000)
    assert {fn for fn, _ in db.calls} == published("rada_api")
    assert not published("rada_worker")


async def test_a_long_range_asks_for_fewer_vehicles_a_page_and_never_for_none():
    db = RecordingDb("rada_api")
    s = ReportsStore(db)
    asked = []
    for days in (1, 31, 60, 366, 3660):
        await s.vehicle_days(ACTOR, TENANT, DAY, days, None, 200)
        asked.append(db.args_of("reports.vehicle_days")[-1])
    assert asked == [200, 200, 103, 16, 1]


async def test_an_export_cursor_reaches_both_keyset_parameters():
    db = RecordingDb("rada_api")
    at = datetime(2026, 10, 20, 5, tzinfo=UTC)
    await ReportsStore(db).export_rows(ACTOR, TENANT, DAY, 7, ExportCursor(at, TRIP), 100)
    assert db.args_of("reports.export_rows") == (ACTOR, TENANT, DAY, 7, at, TRIP, 100)
    await ReportsStore(db).export_rows(ACTOR, TENANT, DAY)
    assert db.args_of("reports.export_rows")[4:6] == (None, None)


async def test_the_export_reads_through_the_published_procedure():
    db = RecordingDb("rada_api")
    chunks = [c async for c in TripsExport(ReportsStore(db), 500).chunks(ACTOR, TENANT, DAY, 7)]
    assert len(chunks) == 2 and [fn for fn, _ in db.calls] == ["reports.export_rows"]


def test_models_match_the_published_shapes():
    assert_matches_type(FleetDay, "reports.fleet_day_t")
    assert_matches_type(VehicleDay, "reports.vehicle_day_t")
    assert_matches_type(ExportRow, "reports.export_row_t")
