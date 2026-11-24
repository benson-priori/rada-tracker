import asyncio
import logging
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import timedelta
from uuid import UUID

from rada.core.errors import Conflict, RadaError, error_code
from rada.core.outbox import retryable, suspect
from rada.trips.engine_store import EngineStore
from rada.trips.engines import V1, EngineChoice, TripEngine, fixed
from rada.trips.models import EngineWork
from rada.trips.telemetry import PositionReader
from rada.trips.zones import ZoneSet

log = logging.getLogger("rada.trips.runner")

ZoneLookup = Callable[[UUID], Awaitable[ZoneSet]]

APPLIED, RESET, EMPTY, BEHIND, FAILED = "applied", "state_reset", "nothing_new", "cursor_behind", "failed"
OUTCOMES = (APPLIED, RESET, EMPTY, BEHIND, FAILED)
PROGRESS = frozenset({APPLIED, RESET})
OVER_BUDGET = "vehicle_budget_exceeded"
CALLS_OUTSIDE_BUDGET = 4
"""Waits on the database a vehicle of a call's first wave sits through outside its budget: the work list, its tenant's
zones, its thresholds and engine switch, which are read together (`engines.per_tenant`), and its set-aside. The
call's step timeout must outlast them and the budget, or a vehicle that always runs over is cancelled before it is
set aside."""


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
    vehicles cannot keep the loop hot. Zones and the engine are read once per tenant per call, so every batch of a
    tenant in a call runs under the same engine and settings, and two tenants of one call can be on different
    engines."""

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
        tenants: dict[UUID, asyncio.Task[tuple[ZoneSet, TripEngine]]] = {}
        outcomes: Counter[str] = Counter()

        async def serve(w: EngineWork) -> None:
            async with bulkhead:
                if stop.is_set():
                    return
                try:
                    if w.tenant_id not in tenants:
                        tenants[w.tenant_id] = asyncio.ensure_future(self._for_tenant(w.tenant_id))
                    outcome = await self._within_budget(w, *await tenants[w.tenant_id])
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
            for lookup in tenants.values():
                lookup.cancel()
        looked = sum(outcomes.values())
        advanced = sum(outcomes[o] for o in PROGRESS)
        return EngineRun(looked, dict(outcomes), more=len(work) >= limit and looked == len(work) and advanced > 0)

    async def _for_tenant(self, tenant: UUID) -> tuple[ZoneSet, TripEngine]:
        return await self.zones(tenant), await self.engines(tenant)

    async def _within_budget(self, w: EngineWork, zones: ZoneSet, engine: TripEngine) -> str:
        try:
            async with asyncio.timeout(self.budget.total_seconds()) as within:
                return await self._serve(w, zones, engine)
        except TimeoutError:
            if within.expired():
                raise RadaError("vehicle over its budget", code=OVER_BUDGET) from None
            raise

    async def _serve(self, w: EngineWork, zones: ZoneSet, engine: TripEngine) -> str:
        state = await self.store.state(w.vehicle_id)
        cursor = state.cursor if state else None
        after = max(w.after, cursor[0]) if cursor else w.after
        positions, _ = await self.positions.since(w.imei, after, limit=self.page, until=w.until)
        if not positions:
            return EMPTY
        batch = engine.run(state.state if state else None, positions, zones, cursor)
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


def _warn(event: str, *, exc_info: bool = False, **fields: object) -> None:
    log.warning(event, extra={"event": event, **fields}, exc_info=exc_info)


def outage(e: Exception) -> bool:
    """The database could not be reached or could not take the call: no vehicle is the cause, so the whole call stops.
    A deadlock or a timeout on the statement itself can be the vehicle's, and stays its own failure."""
    return retryable(e) and not suspect(e)
