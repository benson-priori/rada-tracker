import asyncio
import logging
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from itertools import takewhile
from uuid import UUID

from rada.core.errors import Conflict, RadaError, error_code
from rada.core.opday import operating_day, operating_day_bounds
from rada.core.outbox import retryable, suspect
from rada.trips.engine_store import EngineStore
from rada.trips.engines import V1, EngineChoice, TripEngine, fixed
from rada.trips.models import EngineState, EngineWork
from rada.trips.positions import Position
from rada.trips.telemetry import PositionReader
from rada.trips.zones import ZoneSet

log = logging.getLogger("rada.trips.runner")

ZoneLookup = Callable[[UUID], Awaitable[ZoneSet]]
EngineFor = Callable[[UUID, date], Awaitable[TripEngine]]

APPLIED, RESET, EMPTY, BEHIND, FAILED = "applied", "state_reset", "nothing_new", "cursor_behind", "failed"
OUTCOMES = (APPLIED, RESET, EMPTY, BEHIND, FAILED)
PROGRESS = frozenset({APPLIED, RESET})
OVER_BUDGET = "vehicle_budget_exceeded"
CALLS_OUTSIDE_BUDGET = 4
"""Waits on the database a vehicle of a call's first wave sits through outside its budget: the work list, its tenant's
zones, its thresholds, engine switch and the rules adopted for its batch's day with their termini, which are read
together (`engines.per_tenant`), and its set-aside. The call's step timeout must outlast them
and the budget, or a vehicle that always runs over is cancelled before it is set aside."""


@dataclass(frozen=True, slots=True)
class EngineRun:
    looked: int
    outcomes: dict[str, int] = field(default_factory=dict)
    more: bool = False


class TripRunner:
    """Feeds each vehicle with work its device's new positions, one batch per vehicle per call, and writes what the
    engine made of them in one transaction (`trips.engine_apply`). The work list puts the vehicle served longest ago
    first, so a call serves the head of the queue and a served vehicle goes to the back.

    A vehicle whose batch fails for a reason of its own is counted as `failed`, logged, and sent to the back as well
    (`trips.engine_attempt_failed`), so vehicles that fail every time cost one slot per pass over the fleet and cannot
    starve the rest. A vehicle whose batch runs past its `budget` fails the same way (`vehicle_budget_exceeded`):
    were it left to the call's step timeout, the cancel would skip the set-aside and the vehicle would head the work
    list on every call. An outage is nobody's vehicle: it cancels the call's other batches and raises, as a failure to
    read the work list does, so the loop backs off. A batch another worker already wrote is refused as
    `cursor_backwards` and counted as `cursor_behind`. A page in which no vehicle advanced is not `more`, so failing
    vehicles cannot keep the loop hot.

    Zones are read once per tenant per call, and the engine once per tenant and operating day: a batch ends with the
    operating day its first position falls in and runs under the rules in force on that day, so positions from before
    the day a fleet's rules change are built by the old rules however late they are read, and a vehicle catching up
    across the day's start reads the rest in a later batch. Two tenants of one call can be on different engines. A
    tenant's reads are shared by its vehicles, so waiting on them does not count toward a vehicle's budget."""

    def __init__(
        self,
        store: EngineStore,
        positions: PositionReader,
        zones: ZoneLookup,
        *,
        budget: timedelta,
        page: int = 500,
        engines: EngineChoice | None = None,
    ):
        self.store = store
        self.positions = positions
        self.zones = zones
        self.page = page
        self.budget = budget
        self.engines = engines or fixed(V1())

    async def run_once(self, limit: int, concurrency: int, stop: asyncio.Event) -> EngineRun:
        work = await self.store.work_list(limit)
        if not work:
            return EngineRun(0)
        bulkhead = asyncio.Semaphore(concurrency)
        zones: dict[UUID, asyncio.Task[ZoneSet]] = {}
        engines: dict[tuple[UUID, date], asyncio.Task[TripEngine]] = {}
        outcomes: Counter[str] = Counter()

        def engine_for(tenant: UUID, day: date) -> asyncio.Task[TripEngine]:
            if (tenant, day) not in engines:
                engines[tenant, day] = asyncio.ensure_future(self.engines(tenant, day))
            return engines[tenant, day]

        async def serve(w: EngineWork) -> None:
            async with bulkhead:
                if stop.is_set():
                    return
                try:
                    if w.tenant_id not in zones:
                        zones[w.tenant_id] = asyncio.ensure_future(self.zones(w.tenant_id))
                    outcome = await self._serve(w, await zones[w.tenant_id], engine_for)
                except Exception as e:
                    if outage(e):
                        raise
                    outcome = FAILED
                    _warn(
                        "trips.engine_failed",
                        exc_info=not isinstance(e, RadaError),
                        vehicle_id=str(w.vehicle_id),
                        error=error_code(e),
                    )
                    await self._set_aside(w.vehicle_id)
                outcomes[outcome] += 1

        try:
            async with asyncio.TaskGroup() as tg:
                for w in work:
                    tg.create_task(serve(w))
        except ExceptionGroup as group:
            raise group.exceptions[0] from None
        finally:
            for lookup in (*zones.values(), *engines.values()):
                lookup.cancel()
        looked = sum(outcomes.values())
        advanced = sum(outcomes[o] for o in PROGRESS)
        return EngineRun(looked, dict(outcomes), more=len(work) >= limit and looked == len(work) and advanced > 0)

    async def _serve(self, w: EngineWork, zones: ZoneSet, engine_for: EngineFor) -> str:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.budget.total_seconds()
        state, positions = await _budgeted(deadline, self._read(w))
        if not positions:
            return EMPTY
        day = operating_day(positions[0].time)
        waited = loop.time()
        engine = await engine_for(w.tenant_id, day)
        deadline += loop.time() - waited
        return await _budgeted(deadline, self._write(w, state, _on(day, positions), zones, engine))

    async def _read(self, w: EngineWork) -> tuple[EngineState | None, list[Position]]:
        state = await self.store.state(w.vehicle_id)
        cursor = state.cursor if state else None
        after = max(w.after, cursor[0]) if cursor else w.after
        positions, _ = await self.positions.since(w.imei, after, limit=self.page, until=w.until)
        return state, positions

    async def _write(
        self, w: EngineWork, state: EngineState | None, positions: list[Position], zones: ZoneSet, engine: TripEngine
    ) -> str:
        batch = engine.run(state.state if state else None, positions, zones, state.cursor if state else None)
        try:
            await self.store.apply(w.vehicle_id, batch)
        except Conflict as e:
            if e.code == "cursor_backwards":
                return BEHIND
            raise
        if batch.reset:
            _warn("trips.engine_state_reset", vehicle_id=str(w.vehicle_id), reason=str(batch.reset))
            return RESET
        return APPLIED

    async def _set_aside(self, vehicle: UUID) -> None:
        try:
            await self.store.attempt_failed(vehicle)
        except Exception as e:
            if outage(e):
                raise
            _warn("trips.engine_set_aside_failed", vehicle_id=str(vehicle), error=error_code(e))


async def _budgeted[T](deadline: float, work: Awaitable[T]) -> T:
    try:
        async with asyncio.timeout_at(deadline) as within:
            return await work
    except TimeoutError:
        if within.expired():
            raise RadaError("vehicle over its budget", code=OVER_BUDGET) from None
        raise


def _on(day: date, positions: list[Position]) -> list[Position]:
    """The positions of operating day `day` at the head of `positions`, which are oldest first."""
    end = operating_day_bounds(day)[1]
    return list(takewhile(lambda p: p.time < end, positions))


def _warn(event: str, *, exc_info: bool = False, **fields: object) -> None:
    log.warning(event, extra={"event": event, **fields}, exc_info=exc_info)


def outage(e: Exception) -> bool:
    """The database could not be reached or could not take the call: no vehicle is the cause, so the whole call stops.
    A deadlock or a timeout on the statement itself can be the vehicle's, and stays its own failure."""
    return retryable(e) and not suspect(e)
