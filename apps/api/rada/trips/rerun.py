"""A vehicle's window rebuilt after a late record: ingest stored a position behind the engine's cursor, so the live
engine never saw it. The window runs from a quiet point at or before the late record (the end of the trip before
it, or the start of its operating day) to the next quiet point the live engine has passed (the start of its open
trip, or its cursor), so no open trip crosses either end and the live engine's state stays as it is.

The window is replayed through a fresh engine, as history is (`history.replay`), from `LEAD_IN` before it, and the
trips and excursions leaving inside it replace the stored ones in one transaction. A rebuilt trip keeps the id of the
stored trip that started when it did, else of the one it overlaps most, so payments, assignments and alerts stay
joined when a late record moves a start, and the same positions always give the same trips with the same ids."""

import asyncio
import json
import logging
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, astuple, dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from rada.core.db import Db
from rada.core.errors import RadaError, error_code
from rada.core.records import from_row
from rada.trips.engines import V1, EngineChoice, TripEngine, fixed
from rada.trips.history import HistoryPlan, replay
from rada.trips.positions import Position
from rada.trips.runner import outage
from rada.trips.telemetry import to_position
from rada.trips.trip import parse_time
from rada.trips.zones import ZoneSet

log = logging.getLogger("rada.trips.rerun")

REBUILT, SKIPPED, FAILED, TIMEOUT = "rebuilt", "skipped", "failed", "timeout"
OUTCOMES = (REBUILT, SKIPPED, FAILED, TIMEOUT)
LEAD_IN = timedelta(days=1)
"""How far before the window the fresh engine starts reading, so it holds what the live engine held at the window's
start: where the vehicle has stood since before it, so a park across the day start is one overnight park and not two
short ones, and the last overnight park. What leaves before the window is the stored trips' and is not rebuilt."""
STAGE = timedelta(minutes=30)
"""How long before a departure a fare paid at the stage still belongs to it: `payments.job_process_inbox`'s default,
so a gone trip's payments are placed again as the inbox placed them."""
SKIP = frozenset({"rerun_none", "rerun_not_ready", "rerun_stale", "engine_moved"})
"""Another worker, a newer late record or the live engine got to the day first: it is left to the next listing, which
serves it again or no longer lists it."""


@dataclass(frozen=True, slots=True)
class Stored:
    id: UUID
    started_at: datetime
    ended_at: datetime

    def overlap(self, started_at: datetime, ended_at: datetime) -> timedelta:
        return min(self.ended_at, ended_at) - max(self.started_at, started_at)


@dataclass(frozen=True, slots=True)
class Window:
    imei: str
    day: date
    from_at: datetime
    until: datetime
    zones: ZoneSet
    trips: tuple[Stored, ...]
    late_from: datetime
    revision: int


@dataclass(frozen=True, slots=True)
class Plan:
    """The rebuilt trips, each with the id of the stored trip it replaces or None for a new one, and the stored
    trips no rebuilt trip replaces, which the apply removes or, while something still points at one, keeps. The
    rebuilt excursions replace the stored ones leaving inside the window."""

    trips: tuple[dict[str, Any], ...]
    gone: tuple[UUID, ...]
    excursions: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True, slots=True)
class Applied:
    """What the apply did: trips written, and gone trips deleted or kept because something still points at them.
    `rematched` counts payments placed on a trip: the gone trips' matched ones, and those left unmatched because
    their trip came late. `unmatched` counts the gone trips' payments no trip covers now, and `moved` their other
    payments, which moved to the rebuilt trip in progress at the gone trip's start."""

    written: int = 0
    deleted: int = 0
    kept_referenced: int = 0
    rematched: int = 0
    unmatched: int = 0
    moved: int = 0

    def __add__(self, other: "Applied") -> "Applied":
        return Applied(*(a + b for a, b in zip(astuple(self), astuple(other), strict=True)))


@dataclass(frozen=True, slots=True)
class Rerun:
    day: date
    positions: int
    trips: int
    kept: int
    gone: int
    applied: Applied


class RerunSide(Protocol):
    async def window(self, vehicle: UUID, day: date) -> Window: ...

    async def positions(self, vehicle: UUID, after: datetime, until: datetime, limit: int) -> list[Position]: ...

    async def apply(self, vehicle: UUID, window: Window, plan: Plan, engine_version: int) -> Applied: ...


def reconcile(stored: Sequence[Stored], rebuilt: Sequence[dict[str, Any]]) -> Plan:
    """Each rebuilt trip keeps the id of the stored trip that started at the same moment, else of the one it overlaps
    most, one to one, a tie going to the nearer start: a late record or engine version 2's midpoint times move a start,
    and the trip must stay joined. Spans that only touch at an end share nothing. The same start is matched first, so
    no rebuilt trip is written onto a start that another stored trip still holds (trips_one_per_start)."""
    pairs = []
    for i, t in enumerate(rebuilt):
        start, end = parse_time(t["started_at"]), parse_time(t["ended_at"])
        for s in stored:
            shared = s.overlap(start, end)
            if start == s.started_at or shared > timedelta(0):
                pairs.append((start != s.started_at, -shared, abs(start - s.started_at), s.started_at, i, s.id))
    ids: dict[int, UUID] = {}
    kept: set[UUID] = set()
    for *_, i, stored_id in sorted(pairs):
        if i not in ids and stored_id not in kept:
            ids[i] = stored_id
            kept.add(stored_id)
    trips = tuple({**t, "id": ids.get(i)} for i, t in enumerate(rebuilt))
    return Plan(trips, tuple(s.id for s in sorted(stored, key=lambda s: s.started_at) if s.id not in kept))


async def rerun(side: RerunSide, vehicle: UUID, day: date, engine: TripEngine | None = None) -> Rerun:
    """An excursion still out at the window's end is left out: the live engine, which has passed that point, holds
    it and writes it as an excursion or a trip."""
    window = await side.window(vehicle, day)
    replayed = await replay(_WindowSide(side, window), vehicle, engine)

    def inside(at: str) -> bool:
        return window.from_at < parse_time(at) < window.until

    rebuilt = [t for t in replayed.trips if inside(t["started_at"])]
    excursions = tuple(x for x in replayed.excursions if inside(x["exited_at"]))
    plan = replace(reconcile(window.trips, rebuilt), excursions=excursions)
    applied = await side.apply(vehicle, window, plan, replayed.engine_version)
    kept = sum(t["id"] is not None for t in plan.trips)
    return Rerun(day, replayed.total().positions, len(plan.trips), kept, len(plan.gone), applied)


class _WindowSide:
    """The window led in by `LEAD_IN`, as `history.replay` reads a span: positions after a time, never past the
    window's end."""

    def __init__(self, side: RerunSide, window: Window):
        self.side, self.w = side, window
        self.from_at = window.from_at - LEAD_IN

    async def plan(self, vehicle: UUID) -> HistoryPlan:
        return HistoryPlan(self.w.imei, self.from_at, self.w.until, self.w.zones)

    async def positions(self, vehicle: UUID, after: datetime | None, limit: int) -> list[Position]:
        return await self.side.positions(vehicle, after or self.from_at, self.w.until, limit)

    async def apply(self, vehicle: UUID, trips: list[dict[str, Any]], engine_version: int) -> int:
        raise NotImplementedError


class PgRerun:
    """The re-run procedures (`trips.rerun_*`, rada_worker). The apply carries the window's revision, so a late
    record stored after the window was read makes it fail with `rerun_stale` and the day is listed again."""

    def __init__(self, db: Db):
        self.db = db

    async def work(self, limit: int = 100, settle: timedelta = timedelta(minutes=2)) -> list[tuple[UUID, date, UUID]]:
        """The queued days as (vehicle, day, the vehicle's tenant). `settle`: how long a day rests after its last late
        batch, so a tracker flushing its buffer finishes first."""
        rows = await self.db.call("trips.rerun_work_list", limit, settle)
        return [(r["vehicle_id"], r["day"], r["tenant_id"]) for r in rows]

    async def window(self, vehicle: UUID, day: date) -> Window:
        r = await self.db.call_one("trips.rerun_window", vehicle, day)
        zones, trips, routes = (
            json.loads(r[k]) if isinstance(r[k], str) else r[k] for k in ("zones", "trips", "routes")
        )
        stored = tuple(
            Stored(UUID(t["id"]), parse_time(t["started_at"]), parse_time(t["ended_at"])) for t in trips or ()
        )
        return Window(
            r["imei"],
            day,
            r["from_at"],
            r["until"],
            ZoneSet.from_engine_row(r["zone_set_version"], zones, routes),
            stored,
            r["late_from"],
            r["revision"],
        )

    async def positions(self, vehicle: UUID, after: datetime, until: datetime, limit: int) -> list[Position]:
        rows = await self.db.call("trips.rerun_positions", vehicle, after, until, limit)
        return [to_position(r) for r in rows]

    async def apply(self, vehicle: UUID, window: Window, plan: Plan, engine_version: int) -> Applied:
        trips = [{**t, "id": None if t["id"] is None else str(t["id"])} for t in plan.trips]
        payload, excursions = (json.dumps(v, separators=(",", ":"), allow_nan=False) for v in (trips, plan.excursions))
        row = await self.db.call_one(
            "trips.rerun_apply",
            vehicle,
            window.day,
            window.revision,
            window.from_at,
            window.until,
            engine_version,
            payload,
            list(plan.gone),
            STAGE,
            excursions,
        )
        return from_row(Applied, row)

    async def attempt_failed(self, vehicle: UUID, day: date) -> None:
        """Sends a day whose re-run failed to the back of the work list; its window stays as it was."""
        await self.db.call_value("trips.rerun_attempt_failed", vehicle, day)


@dataclass(frozen=True, slots=True)
class RerunRun:
    listed: int
    rebuilt: int = 0
    skipped: int = 0
    failed: int = 0
    timed_out: int = 0
    applied: Applied = Applied()
    more: bool = False

    @property
    def outcomes(self) -> dict[str, int]:
        """The call's days by outcome, keyed as `OUTCOMES`; each day tried has one."""
        counts = (self.rebuilt, self.skipped, self.failed, self.timed_out)
        return dict(zip(OUTCOMES, counts, strict=True))


class RerunJob:
    """Rebuilds the listed vehicle-days, oldest first and one at a time, checking `stop` between them.

    A day the apply refuses as `outside_window` is logged as an error: the rebuild and the window disagree, which is a
    defect, not a race. Either way the day stays queued and is sent to the back of the work list
    (`trips.rerun_attempt_failed`), so days that fail every time cost one slot per pass over the queue and cannot
    starve the rest. Each day has `budget` to rebuild in, and one over it is sent back the same way but counts as
    timed out, not failed, so ops can alert on it: were it left to the caller's timeout, the cancel would skip the
    set-aside and the day would head the list on every call. An outage raises, as the trip runner's does, so the loop
    backs off. A page in which no day was rebuilt is not `more`, so days that cannot be rebuilt cannot keep the loop
    hot. A day is re-run under its tenant's engine (`engines.per_tenant` in the worker), asked once per tenant and day
    per page as of the start of that day, so a day is rebuilt by the rules the fleet had adopted when it began, a
    switch applies from the next page, and the re-run never rewrites a tenant's trips under another version than the
    live engine's."""

    def __init__(
        self,
        store: PgRerun,
        *,
        limit: int,
        settle: timedelta,
        budget: timedelta,
        engines: EngineChoice | None = None,
    ):
        self.store, self.limit, self.settle, self.budget = store, limit, settle, budget
        self.engines = engines or fixed(V1())

    @property
    def longest(self) -> float:
        """Seconds the days of one call may take together: every listed day at its budget."""
        return self.limit * self.budget.total_seconds()

    async def run_once(self, stop: asyncio.Event) -> RerunRun:
        work = await self.store.work(self.limit, self.settle)
        if not work:
            return RerunRun(0)
        chosen: dict[tuple[UUID, date], TripEngine] = {}
        outcomes: Counter[str] = Counter()
        applied = Applied()
        for vehicle, day, tenant in work:
            if stop.is_set():
                break
            fields = {"vehicle_id": str(vehicle), "day": day.isoformat()}
            try:
                async with asyncio.timeout(self.budget.total_seconds()) as within:
                    if (tenant, day) not in chosen:
                        chosen[tenant, day] = await self.engines(tenant, day)
                    done = await rerun(self.store, vehicle, day, chosen[tenant, day])
            except Exception as e:
                if within.expired():
                    outcome = _over_budget(self.budget, fields)
                elif outage(e):
                    raise
                else:
                    outcome = _failed(e, fields)
                if outcome != SKIPPED:
                    await self._set_aside(vehicle, day, fields)
                outcomes[outcome] += 1
                continue
            outcomes[REBUILT] += 1
            applied += done.applied
            counts = {"positions": done.positions, "trips": done.trips, "kept": done.kept, "gone": done.gone}
            _log(logging.INFO, "trips.rerun_applied", **fields, **counts, **asdict(done.applied))
        rebuilt = outcomes[REBUILT]
        more = len(work) >= self.limit and rebuilt > 0
        return RerunRun(len(work), *(outcomes[o] for o in OUTCOMES), applied=applied, more=more)

    async def _set_aside(self, vehicle: UUID, day: date, fields: dict[str, str]) -> None:
        try:
            await self.store.attempt_failed(vehicle, day)
        except Exception as e:
            if outage(e):
                raise
            _log(logging.WARNING, "trips.rerun_set_aside_failed", **fields, error=error_code(e))


def _failed(e: Exception, fields: dict[str, str]) -> str:
    code = error_code(e)
    if code in SKIP:
        _log(logging.INFO, "trips.rerun_skipped", **fields, error=code)
        return SKIPPED
    if code == "outside_window":
        _log(logging.ERROR, "trips.rerun_outside_window", **fields, error=code)
    else:
        _log(logging.WARNING, "trips.rerun_failed", exc_info=not isinstance(e, RadaError), **fields, error=code)
    return FAILED


def _over_budget(budget: timedelta, fields: dict[str, str]) -> str:
    _log(logging.WARNING, "trips.rerun_failed", **fields, error="rerun_timeout", budget_s=budget.total_seconds())
    return TIMEOUT


def _log(level: int, event: str, *, exc_info: bool = False, **fields: object) -> None:
    log.log(level, event, extra={"event": event, **fields}, exc_info=exc_info)
