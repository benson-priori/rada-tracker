"""A tenant's last days replayed through two engines in memory, so the user can see what engine 3 would do before it
is switched on anywhere.

It writes nothing. The replay is `history.replay`, the same code that rebuilds a vehicle's past, over a window of the
live positions instead of a legacy span; the side it is given raises if anything asks it to apply a trip, so the
no-write promise holds by construction and not by care. Each engine makes its own pass over the window, so one
engine's batch limits can never move another's cursor."""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from rada.core.db import Db
from rada.trips.engines import TripEngine
from rada.trips.evaluation.tally import Comparison, Counts, Pair, day_of, kind_of, loops_of
from rada.trips.history import HistoryPlan, Replayed, replay
from rada.trips.positions import Position
from rada.trips.telemetry import to_position
from rada.trips.zones import ZoneSet

PAGE = 5000
MAX_DAYS = 90


class CompareSide(Protocol):
    async def vehicles(self, tenant: UUID) -> list[tuple[UUID, str, str]]: ...

    async def zones(self, tenant: UUID) -> ZoneSet: ...

    async def positions(self, vehicle: UUID, after: datetime, until: datetime, limit: int) -> list[Position]: ...


@dataclass(frozen=True, slots=True)
class Window:
    from_at: datetime
    until: datetime
    days: int

    @classmethod
    def ending(cls, at: datetime, days: int) -> "Window":
        if not 1 <= days <= MAX_DAYS:
            raise ValueError("days_invalid")
        return cls(at - timedelta(days=days), at, days)


@dataclass(frozen=True, slots=True)
class OneVehicle:
    """`history.replay`'s side for one vehicle over the window. Its `apply` exists only to refuse: a comparison that
    ever tried to write would fail loudly rather than touch the tenant's trips."""

    side: CompareSide
    plan_: HistoryPlan
    window: Window

    async def plan(self, vehicle: UUID) -> HistoryPlan:
        return self.plan_

    async def positions(self, vehicle: UUID, after: datetime | None, limit: int) -> list[Position]:
        return await self.side.positions(vehicle, after or self.window.from_at, self.window.until, limit)

    async def apply(
        self, vehicle: UUID, trips: list[dict[str, Any]], engine_version: int, excursions: Sequence[dict[str, Any]] = ()
    ) -> int:
        raise AssertionError("trips compare replays in memory and never writes")


def tally_into(pair_of: Callable[[Any], Pair], side: Callable[[Pair], Counts], out: Replayed) -> None:
    """One engine's replay into the day it belongs to: a trip by the day it started, a noise run by the day it left."""
    for trip in out.trips:
        side(pair_of(day_of(trip, "started_at"))).trip()
    for run in list(out.excursions) + list(out.still_out):
        side(pair_of(day_of(run, "exited_at"))).noise(kind_of(run), loops_of(run))


async def compare(
    side: CompareSide,
    tenant: UUID,
    window: Window,
    base: TripEngine,
    candidate: TripEngine,
    progress: Callable[[str], None] = lambda plate: None,
) -> Comparison:
    zones = await side.zones(tenant)
    out = Comparison(window.days, base.version, candidate.version)
    for vehicle, plate, imei in await side.vehicles(tenant):
        progress(plate)
        one = OneVehicle(side, HistoryPlan(imei, window.from_at, window.until, zones), window)
        counted = out.vehicle(plate)
        for engine, which in ((base, lambda p: p.before), (candidate, lambda p: p.after)):
            tally_into(counted.day, which, await replay(one, vehicle, engine))
    return out


class PgCompare:
    """The live side, as `rada_worker`: the tenant's vehicles and published zones, and the positions of one vehicle in
    the window. Every call is a read; the role holds no write on trips."""

    def __init__(self, db: Db) -> None:
        self.db = db

    async def vehicles(self, tenant: UUID) -> list[tuple[UUID, str, str]]:
        """Each active vehicle with a tracker, named by its plate: its latest device link gives the imei, and
        `fleet.vehicle_for_imei` the plate, so the report reads as the owner's own list."""
        latest: dict[UUID, str] = {}
        for r in await self.db.call("fleet.auto_zone_sources", tenant):
            latest[r["vehicle_id"]] = r["imei"]
        found = []
        for vehicle, imei in latest.items():
            named = await self.db.call("fleet.vehicle_for_imei", imei, None)
            found.append((vehicle, named[0]["plate"] if named else imei, imei))
        return found

    async def zones(self, tenant: UUID) -> ZoneSet:
        rows = await self.db.call("fleet.zone_set_for_engine", tenant)
        if not rows:
            raise ValueError("zones_unpublished")
        r = rows[0]
        zones, routes = (json.loads(r[k]) if isinstance(r[k], str) else r[k] for k in ("zones", "routes"))
        return ZoneSet.from_engine_row(r["version"], zones, routes)

    async def positions(self, vehicle: UUID, after: datetime, until: datetime, limit: int) -> list[Position]:
        rows = await self.db.call("trips.rerun_positions", vehicle, after, until, limit)
        return [to_position(r) for r in rows]
