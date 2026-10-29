from datetime import date, datetime
from uuid import UUID

from rada.core.db import Db
from rada.core.records import from_row, from_row_or_none, from_rows
from rada.trips.models import Expected, Trip


class TripsStore:
    """The `rada_api` trip reads: a day's trips, one trip, the trips open now, and what a route usually takes."""

    def __init__(self, db: Db):
        self.db = db

    async def list_for_day(self, actor: UUID, tenant: UUID, day: date, vehicle: UUID | None = None) -> list[Trip]:
        return from_rows(Trip, await self.db.call("trips.list_for_day", actor, tenant, day, vehicle))

    async def trip_get(self, actor: UUID, tenant: UUID, trip: UUID) -> Trip:
        return from_row(Trip, await self.db.call_one("trips.trip_get", actor, tenant, trip))

    async def live_for_tenant(self, actor: UUID, tenant: UUID) -> list[Trip]:
        return from_rows(Trip, await self.db.call("trips.live_for_tenant", actor, tenant))

    async def expected_for_route(
        self, actor: UUID, tenant: UUID, route_key: str, at: datetime | None = None
    ) -> Expected | None:
        row = await self.db.call_one("trips.expected_for_route", actor, tenant, route_key, at)
        return from_row_or_none(Expected, row)
