from datetime import datetime, timedelta
from uuid import UUID

from rada.adapters.geocoder.port import Cell
from rada.core.db import Db
from rada.core.records import from_row
from rada.fleet.models import LearnedPlaceKind, Observed


class FleetJobs:
    """The `rada_worker` writes of fleet: counting learned places from closed trips, and pruning their visits."""

    def __init__(self, db: Db):
        self.db = db

    async def observe_place(
        self,
        *,
        tenant: UUID,
        vehicle: UUID,
        trip: UUID,
        kind: LearnedPlaceKind,
        cell: Cell,
        lat: float,
        lon: float,
        at: datetime,
        name: str | None = None,
    ) -> Observed:
        """Counts the trip once at the place of its cell and kind; a repeat for the same trip changes nothing and
        returns that place with `is_new` false. `name` is the geocoder's for the cell and only names a place that
        has none."""
        row = await self.db.call_one(
            "fleet.learned_place_observe",
            tenant,
            vehicle,
            trip,
            kind,
            cell.size,
            cell.lat,
            cell.lon,
            float(lat),
            float(lon),
            at,
            name,
        )
        return from_row(Observed, row)

    async def prune_learned_visits(self, *, keep: timedelta, limit: int = 10_000) -> int:
        """Deletes at most `limit` visit rows older than `keep`, oldest first; returns the count, so the caller
        repeats while it equals `limit`. A place's lifetime `visits` is not reduced."""
        return int(await self.db.call_value("fleet.job_prune_learned_visits", keep, limit))
