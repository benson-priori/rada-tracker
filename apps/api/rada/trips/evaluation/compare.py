"""A tenant's last days replayed in memory, through two engines or over new zones, so the user can see what engine 3
or a set of zones would do before either reaches a live vehicle.

It writes nothing. The replay is `history.replay`, the same code that rebuilds a vehicle's past, over a window of the
live positions instead of a legacy span; the side it is given raises if anything asks it to apply a trip, so the
no-write promise holds by construction and not by care. Each replay makes its own pass over the window, so one
engine's batch limits can never move another's cursor."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from rada.core.db import Db
from rada.trips.engines import TripEngine
from rada.trips.evaluation.tally import Comparison, Counts, Differences, Pair, day_of, kind_of, loops_of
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


@dataclass(frozen=True, slots=True)
class Setup:
    """What one replay runs on: an engine over a set of zones, and the words the report calls it by."""

    words: str
    engine: TripEngine
    zones: ZoneSet

    async def replayed(self, side: CompareSide, vehicle: UUID, imei: str, window: Window) -> Replayed:
        plan = HistoryPlan(imei, window.from_at, window.until, self.zones)
        return await replay(OneVehicle(side, plan, window), vehicle, self.engine)


async def against_today(
    side: CompareSide,
    tenant: UUID,
    window: Window,
    today: Setup,
    others: Sequence[Setup],
    progress: Callable[[str], None] = lambda plate: None,
) -> list[Comparison]:
    """Each of `others` beside `today`, over the same positions. Today is replayed once per vehicle however many
    others there are."""
    found = [Comparison(window.days, today.words, other.words) for other in others]
    for vehicle, plate, imei in await side.vehicles(tenant):
        progress(plate)
        before = await today.replayed(side, vehicle, imei, window)
        for comparison, other in zip(found, others, strict=True):
            after = await other.replayed(side, vehicle, imei, window)
            counted = comparison.vehicle(plate)
            tally_into(counted.day, lambda p: p.before, before)
            tally_into(counted.day, lambda p: p.after, after)
            counted.changes = Differences.between(before.trips, after.trips)
    return found


async def compare(
    side: CompareSide,
    tenant: UUID,
    window: Window,
    base: TripEngine,
    candidate: TripEngine,
    progress: Callable[[str], None] = lambda plate: None,
) -> Comparison:
    zones = await side.zones(tenant)
    today = Setup(f"engine {base.version}, the one in force", base, zones)
    new = Setup(f"engine {candidate.version}", candidate, zones)
    return (await against_today(side, tenant, window, today, [new], progress))[0]


async def compare_new_zones(
    side: CompareSide,
    tenant: UUID,
    window: Window,
    base: TripEngine,
    candidate: TripEngine,
    proposed: ZoneSet,
    progress: Callable[[str], None] = lambda plate: None,
) -> list[Comparison]:
    """Today beside the new zones, twice: under the engine in force, because a published set reaches that engine at
    once and with no switch, and under the candidate, which is where the zones are meant to end up."""
    today = Setup(f"engine {base.version} on the published zones, as it runs today", base, await side.zones(tenant))
    others = [
        Setup(f"engine {base.version} on the new zones, which is what publishing them alone would do", base, proposed),
        Setup(f"engine {candidate.version} on the new zones", candidate, proposed),
    ]
    return await against_today(side, tenant, window, today, others, progress)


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
        return ZoneSet.from_row(rows[0])

    async def positions(self, vehicle: UUID, after: datetime, until: datetime, limit: int) -> list[Position]:
        rows = await self.db.call("trips.rerun_positions", vehicle, after, until, limit)
        return [to_position(r) for r in rows]
