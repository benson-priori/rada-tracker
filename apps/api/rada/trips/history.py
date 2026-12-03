"""A vehicle's history replayed into trips: the span before its live link, which `legacy link` set, through a fresh
engine whose state stays in memory. It never touches the live engine: no cursor, no live trip, no events and no
odometer, and every trip it writes is history, kept out of expected takings and payment alerts. The calls run as the
super `actor` names, through procedures that check `legacy_import` and audit each call."""

import json
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Protocol
from uuid import UUID

from rada.core.db import Db
from rada.trips.engines import V1, TripEngine
from rada.trips.machine import MachineConfig
from rada.trips.outings import NoiseConfig
from rada.trips.positions import Position
from rada.trips.telemetry import to_position
from rada.trips.zones import ZoneSet

PAGE = 5000
APPLY_MAX = 500


@dataclass(frozen=True, slots=True)
class HistoryPlan:
    imei: str
    from_at: datetime
    until: datetime
    zones: ZoneSet


class HistorySide(Protocol):
    async def plan(self, vehicle: UUID) -> HistoryPlan: ...

    async def positions(self, vehicle: UUID, after: datetime | None, limit: int) -> list[Position]: ...

    async def apply(
        self, vehicle: UUID, trips: list[dict[str, Any]], engine_version: int, excursions: Sequence[dict[str, Any]] = ()
    ) -> int: ...


@dataclass(slots=True)
class Day:
    positions: int = 0
    trips: int = 0
    done: int = 0
    distance_m: int = 0


@dataclass(slots=True)
class Replayed:
    """The span's closed trips and its excursions. `still_out` is the excursion the span ended during, cut at its
    last position: the vehicle had neither come back nor gone far enough for a trip, so it never returned."""

    plan: HistoryPlan
    engine_version: int
    trips: list[dict[str, Any]] = field(default_factory=list)
    excursions: list[dict[str, Any]] = field(default_factory=list)
    still_out: list[dict[str, Any]] = field(default_factory=list)
    days: dict[date, Day] = field(default_factory=lambda: defaultdict(Day))
    written: int = 0

    def count(self, trip: dict[str, Any]) -> None:
        d = self.days[datetime.fromisoformat(trip["started_at"]).date()]
        d.trips += 1
        d.done += trip["status"] == "done"
        d.distance_m += trip["distance_m"]
        self.trips.append(trip)

    def total(self) -> Day:
        days = self.days.values()
        return Day(
            sum(d.positions for d in days),
            sum(d.trips for d in days),
            sum(d.done for d in days),
            sum(d.distance_m for d in days),
        )


async def replay(
    side: HistorySide,
    vehicle: UUID,
    engine: TripEngine | None = None,
    progress: Callable[[int, datetime], None] = lambda read, upto: None,
) -> Replayed:
    """Every trip in the span, closed: the one still open at the end is cut at its last position with reason `gap`, so
    nothing is lost and the live engine's first trip starts at or after the span's end. A batch that stops early at
    its close limit leaves the positions after its cursor to be read again. Only an empty page ends the span, since
    a page that would split a time group comes back short."""
    engine = engine or V1()
    plan = await side.plan(vehicle)
    out = Replayed(plan, engine.version)
    state: dict[str, Any] | None = None
    cursor: tuple[datetime, int] | None = None
    read = 0
    while page := await side.positions(vehicle, cursor[0] if cursor else None, PAGE):
        batch = engine.run(state, page, plan.zones, cursor)
        state, cursor = batch.state, (batch.cursor_time, batch.cursor_seq)
        for p in page:
            if p.time <= batch.cursor_time:
                out.days[p.time.date()].positions += 1
                read += 1
        for t in batch.trips:
            if t["status"] != "live":
                out.count(t)
        out.excursions += batch.excursions
        progress(read, batch.cursor_time)
    closed, out.still_out = engine.cut(state)
    for t in closed:
        out.count(t)
    return out


async def write(side: HistorySide, vehicle: UUID, out: Replayed) -> None:
    """Each call takes at most `APPLY_MAX` trips and as many excursions, the most `trips.history_apply` takes."""
    excursions = out.excursions + out.still_out
    for i in range(0, max(len(out.trips), len(excursions)), APPLY_MAX):
        chunk = slice(i, i + APPLY_MAX)
        out.written += await side.apply(vehicle, out.trips[chunk], out.engine_version, excursions[chunk])


class PgHistory:
    def __init__(self, db: Db, actor: UUID):
        self.db, self.actor = db, actor

    async def plan(self, vehicle: UUID) -> HistoryPlan:
        r = await self.db.call_one("trips.history_plan", self.actor, vehicle)
        zones, routes = (json.loads(r[k]) if isinstance(r[k], str) else r[k] for k in ("zones", "routes"))
        return HistoryPlan(
            r["imei"], r["from_at"], r["until"], ZoneSet.from_engine_row(r["zone_set_version"], zones, routes)
        )

    async def thresholds(self) -> MachineConfig:
        """The state machine's thresholds in force, the newest version, read as the super: the replay runs on the
        settings the live engine runs on."""
        (row,) = await self.db.call("trips.thresholds_list", self.actor, None, 1)
        return NoiseConfig.from_thresholds(row)

    async def positions(self, vehicle: UUID, after: datetime | None, limit: int) -> list[Position]:
        rows = await self.db.call("trips.history_positions", self.actor, vehicle, after, limit)
        return [to_position(r) for r in rows]

    async def apply(
        self, vehicle: UUID, trips: list[dict[str, Any]], engine_version: int, excursions: Sequence[dict[str, Any]] = ()
    ) -> int:
        args = (json.dumps(list(v), separators=(",", ":"), allow_nan=False) for v in (trips, excursions))
        return await self.db.call_value("trips.history_apply", self.actor, vehicle, engine_version, *args)
