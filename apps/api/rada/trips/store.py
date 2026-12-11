import json
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from uuid import UUID

from rada.core.db import Db
from rada.core.records import from_row, from_row_or_none, from_rows
from rada.trips.models import (
    Expected,
    RulesAdoption,
    RulesPreview,
    RulesPreviewDay,
    RulesPreviewSummary,
    RulesPreviewTrip,
    Thresholds,
    ThresholdsSet,
    Trip,
    TripCheckpoint,
    TripsPage,
)
from rada.trips.norms import NormConfig, NormTrip, RouteNorm
from rada.trips.positions import Position
from rada.trips.telemetry import to_position


class TripsStore:
    """The `rada_api` side of trips: a day's trips, one trip and its checkpoints, the trips open now, what a route
    usually takes, and the state machine's thresholds, which a staff super lists and sets and whose past days they
    queue to be rebuilt."""

    def __init__(self, db: Db):
        self.db = db

    async def list_for_day(self, actor: UUID, tenant: UUID, day: date, vehicle: UUID | None = None) -> list[Trip]:
        return from_rows(Trip, await self.db.call("trips.list_for_day", actor, tenant, day, vehicle))

    async def day_page(
        self, actor: UUID, tenant: UUID, day: date, vehicle: UUID | None, before: UUID | None, page_size: int
    ) -> TripsPage:
        """Up to `page_size` of the day's trips after `before`, newest first, read as `page_size + 1` to learn whether
        another page follows. A `before` the read would not list gives an empty page, so a cursor cannot tell a caller
        anything about trips it does not see."""
        rows = await self.db.call("trips.list_for_day", actor, tenant, day, vehicle, before, page_size + 1)
        return TripsPage.probed(from_rows(Trip, rows), page_size)

    async def trip_get(self, actor: UUID, tenant: UUID, trip: UUID) -> Trip:
        return from_row(Trip, await self.db.call_one("trips.trip_get", actor, tenant, trip))

    async def checkpoints(self, actor: UUID, tenant: UUID, trip: UUID) -> list[TripCheckpoint]:
        """The checkpoints `trip` was judged against, in route order; none for a trip no learned route judged. The
        read lets in whom `trip_get` lets in, and refuses the rest as `trip_not_found`."""
        return from_rows(TripCheckpoint, await self.db.call("trips.trip_checkpoints_get", actor, tenant, trip))

    async def track(self, actor: UUID, tenant: UUID, trip: UUID) -> list[Position]:
        """The trip's raw fixes, oldest first, thinned evenly by the database past its cap. The read lets in whom
        `trip_get` lets in, and refuses the rest as `trip_not_found`."""
        return [to_position(r) for r in await self.db.call("trips.trip_track", actor, tenant, trip)]

    async def live_for_tenant(self, actor: UUID, tenant: UUID) -> list[Trip]:
        return from_rows(Trip, await self.db.call("trips.live_for_tenant", actor, tenant))

    async def expected_for_route(
        self, actor: UUID, tenant: UUID, route_key: str, at: datetime | None = None
    ) -> Expected | None:
        row = await self.db.call_one("trips.expected_for_route", actor, tenant, route_key, at)
        return from_row_or_none(Expected, row)

    async def route_norms(self, actor: UUID, tenant: UUID, route_key: str | None = None) -> list[RouteNorm]:
        """The tenant's usual trips per route and band, by route key then band start; none for a route with no band
        at or above `norm_min_trips` yet, so the screen hides the line."""
        return from_rows(RouteNorm, await self.db.call("trips.route_norms_for", actor, tenant, route_key))

    async def rules_preview(self, actor: UUID, tenant: UUID) -> RulesPreviewSummary:
        """The fleet's newest rules preview and its vehicle days, read-only; the member's vehicle scope applies."""
        preview = from_row_or_none(RulesPreview, await self.db.call_one("trips.rules_preview_latest", actor, tenant))
        if preview is None:
            return RulesPreviewSummary.of(None, [])
        days = from_rows(RulesPreviewDay, await self.db.call("trips.rules_preview_days", actor, tenant))
        return RulesPreviewSummary.of(preview, days)

    async def rules_preview_day(self, actor: UUID, tenant: UUID, vehicle: UUID, day: date) -> list[RulesPreviewTrip]:
        """Both sides' trips of one vehicle and operating day in the newest preview, built first. A vehicle outside
        the member's scope, of another fleet or unknown has none."""
        return from_rows(RulesPreviewTrip, await self.db.call("trips.rules_preview_day", actor, tenant, vehicle, day))

    async def thresholds_list(self, actor: UUID, before: int | None = None, limit: int = 50) -> list[Thresholds]:
        """Every version of the thresholds, newest first; `before` lists the versions below it."""
        return from_rows(Thresholds, await self.db.call("trips.thresholds_list", actor, before, limit))

    async def thresholds_set(
        self, actor: UUID, expected_version: int, changes: Mapping[str, int | float | None], note: str | None = None
    ) -> ThresholdsSet:
        """Sets the named thresholds as a new version made from `expected_version`; the others keep their values. A
        newer version in force is `thresholds_stale`: reload, show the change and set again."""
        payload = json.dumps(dict(changes), separators=(",", ":"), allow_nan=False)
        row = await self.db.call_one("trips.thresholds_set", actor, expected_version, payload, note)
        return from_row(ThresholdsSet, row)

    async def rerun_back_fill(self, actor: UUID, days: int) -> int:
        """Queues the last `days` operating days, today's included, of every vehicle that had a tracker on them, for
        the re-run job to rebuild under the thresholds in force; returns the vehicle-days queued."""
        return await self.db.call_value("trips.rerun_back_fill", actor, days)

    async def engine_version_set(self, actor: UUID, tenant: UUID, version: int) -> int:
        """Moves one tenant between engine versions 2 and 3, or back; returns the version now in force. It
        applies from the worker's next pass and rebuilds nothing, so a switch can be watched first."""
        return await self.db.call_value("trips.engine_version_set", actor, tenant, version)

    async def rules_adopt(self, actor: UUID, tenant: UUID, proposal: int | None, live_from: datetime) -> RulesAdoption:
        """Builds the fleet's trips by `proposal` from `live_from`, the start of an operating day still to come, or by
        the rules in force again when `proposal` is None. It never changes the engine and rebuilds nothing."""
        return from_row(RulesAdoption, await self.db.call_one("trips.rules_adopt", actor, tenant, proposal, live_from))

    async def rules_adopt_back(
        self, actor: UUID, tenant: UUID, proposal: int | None, live_from: datetime
    ) -> tuple[RulesAdoption, int]:
        """The same change from `live_from`, the start of an operating day that has begun (within the last 90), with
        every day since of each of the fleet's vehicles queued for the re-run in the same transaction, so the trips
        already built are rebuilt by it; returns the row and the vehicle-days queued."""
        row = await self.db.call_one("trips.rules_adopt_back", actor, tenant, proposal, live_from)
        return from_row(RulesAdoption, row), int(row["queued"])

    async def rules_adoptions(self, actor: UUID, tenant: UUID) -> list[RulesAdoption]:
        """The fleet's rules history, the latest start first."""
        return from_rows(RulesAdoption, await self.db.call("trips.rules_adoptions_for", actor, tenant))


class PgNorms:
    """The `rada_worker` side of route norms: the settings that shape them, the completed trips they are learned
    from, and the whole-tenant replace of what was published."""

    def __init__(self, db: Db):
        self.db = db

    async def config(self) -> NormConfig:
        return NormConfig.from_thresholds(await self.db.call_one("trips.thresholds_active"))

    async def trips(
        self,
        tenant: UUID,
        from_: datetime,
        to: datetime,
        after_started: datetime | None = None,
        after_id: UUID | None = None,
        limit: int = 500,
    ) -> list[NormTrip]:
        """The tenant's completed trips with a route key started in [`from_`, `to`), by start then id after the
        keyset of the page before; page while a full page comes back."""
        rows = await self.db.call("trips.route_norm_trips", tenant, from_, to, after_started, after_id, limit)
        return from_rows(NormTrip, rows)

    async def apply(self, tenant: UUID, rows: Sequence[Mapping[str, object]]) -> int:
        """Replaces the tenant's norms with `rows`; an empty list clears them. Returns the rows written."""
        payload = json.dumps(list(rows), separators=(",", ":"), allow_nan=False)
        return await self.db.call_value("trips.route_norms_apply", tenant, payload)
