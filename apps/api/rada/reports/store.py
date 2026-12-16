from datetime import date
from uuid import UUID

from rada.core.db import Db
from rada.core.records import from_row, from_rows
from rada.reports.day_summary import DaySummary, VehicleDayRow, summarise
from rada.reports.models import (
    ExportCursor,
    ExportPage,
    ExportRow,
    FirstDays,
    FleetDay,
    VehicleDay,
    VehicleDaysPage,
    page_vehicles,
)


class ReportsStore:
    """The `rada_api` report reads over `days` operating days ending on `to` (None is today, as the database sees
    it): the fleet per day, each vehicle per day under it, and the trips for the CSV export. Membership, vehicle
    scope, the package and who may see money are decided in SQL, not here."""

    def __init__(self, db: Db):
        self.db = db

    async def first_days(self, actor: UUID, tenant: UUID) -> FirstDays:
        return from_row(FirstDays, await self.db.call_one("reports.first_days", actor, tenant))

    async def fleet_days(self, actor: UUID, tenant: UUID, to: date | None = None, days: int = 1) -> list[FleetDay]:
        return from_rows(FleetDay, await self.db.call("reports.fleet_days", actor, tenant, to, days))

    async def day_summary(self, actor: UUID, tenant: UUID, day: date, vehicle: UUID | None = None) -> DaySummary | None:
        """One operating day for the fleet, or for one vehicle of it. None when `vehicle` is outside the caller's
        scope, so a vehicle of another tenant or another member's plate reads as absent, never as an empty day."""
        rows = from_rows(VehicleDayRow, await self.db.call("reports.day_summary", actor, tenant, day))
        if vehicle is not None:
            rows = [r for r in rows if r.vehicle_id == vehicle]
            if not rows:
                return None
        return summarise(rows)

    async def vehicle_days(
        self,
        actor: UUID,
        tenant: UUID,
        to: date | None = None,
        days: int = 1,
        after_plate: str | None = None,
        limit: int = 50,
    ) -> VehicleDaysPage:
        """`limit` counts vehicles (1 to 200), not rows. A long range gets fewer than asked per page."""
        limit = page_vehicles(limit, days)
        rows = await self.db.call("reports.vehicle_days", actor, tenant, to, days, after_plate, limit)
        return VehicleDaysPage.of(from_rows(VehicleDay, rows), limit)

    async def export_rows(
        self,
        actor: UUID,
        tenant: UUID,
        to: date,
        days: int = 1,
        after: ExportCursor | None = None,
        limit: int = 500,
    ) -> ExportPage:
        """`to` is required: an export takes several calls, and a range read as "today" could move between them.
        Every call is audited in SQL, a made-up cursor included."""
        started, trip = (after.started_at, after.trip_id) if after else (None, None)
        rows = await self.db.call("reports.export_rows", actor, tenant, to, days, started, trip, limit)
        return ExportPage.of(from_rows(ExportRow, rows), limit)
