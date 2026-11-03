import json
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from rada.adapters.geocoder.port import Cell
from rada.core.db import Db
from rada.core.records import from_row, from_rows
from rada.fleet.models import LearnedPlaceKind, LearningTenant, Observed, RoutesPublished


class FleetJobs:
    """The `rada_worker` writes of fleet: counting learned places from closed trips, pruning their visits, and
    publishing the routes the weekly learning finds."""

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

    async def route_learning_tenants(self, after: UUID | None = None, limit: int = 200) -> list[LearningTenant]:
        """The active tenants with a published zone set, by id after `after`, each with its newest published version;
        page with the last tenant while a full page comes back."""
        return from_rows(LearningTenant, await self.db.call("fleet.route_learning_tenants", after, limit))

    async def zone_routes_auto_publish(
        self, tenant: UUID, version: int, routes: Sequence[Mapping[str, Any]]
    ) -> RoutesPublished:
        """Publishes `routes`, learned from the zones of `version`, as a new version of the tenant's set; routes equal
        to the newest set's publish nothing. A newer version is `routes_stale`: learn again from it."""
        payload = json.dumps([dict(r) for r in routes], separators=(",", ":"), allow_nan=False)
        row = await self.db.call_one("fleet.zone_routes_auto_publish", tenant, version, payload)
        return from_row(RoutesPublished, row)
